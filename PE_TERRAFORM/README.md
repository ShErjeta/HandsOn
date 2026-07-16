# PE_TERRAFORM — ML experiment service infrastructure

This is the infra for an ML experiment service: a VPC, an ECS Fargate
service to run it, an S3 bucket for model artifacts, and the IAM roles it
needs to actually work. Below is what's in each file and, more importantly,
why I made the calls I did.

## Layout

- `versions.tf` — provider pins, default tags, the account/AZ lookups everything else depends on
- `vpc.tf` — VPC, public + private subnets, IGW, a NAT gateway, route tables
- `s3.tf` — the model artifacts bucket: versioning, encryption, public-access block, lifecycle
- `iam.tf` — the ECS execution role plus a scoped task role
- `ecs.tf` — cluster, task definition, service, security group, log group
- `outputs.tf` — the IDs/ARNs I'd need to wire in a CI/CD pipeline or an ALB later

## Why I built it this way

**I picked Fargate over an EKS node group.** This is one containerized
service, not a fleet of them — running an EKS node group for it means I'm
now on the hook for AMI patching, node scaling, kubelet version drift, all
to run one task. Fargate's per-task billing and AWS-managed control plane
gets the same outcome without owning a Kubernetes control plane I don't
need yet. If this grows into a dozen services with genuinely different
scheduling needs, EKS becomes the better argument.

**I went with a single NAT gateway instead of one per AZ.** Mostly a cost
call — one per AZ would be 2-3x the NAT spend for redundancy this workload
doesn't obviously need yet. The honest trade-off: if that NAT's AZ has a bad
day, private-subnet egress, image pulls, outbound S3 calls, hitting package
registries it degrades VPC-wide until AWS sorts it out. For an R&D/experiment
service I'm fine with that risk. If this were closer to production-critical,
I'd add one NAT per AZ, and it's a small change, loop the `aws_nat_gateway`
and `aws_eip` resources over `var.az_count` instead of provisioning a single
one.

**There's no ALB, and the service isn't publicly reachable.** The spec asked
for ECS Fargate as the compute layer, not a public-facing endpoint, so tasks
run in private subnets with no public IP reachable only from inside the
VPC. I didn't want to add ingress infrastructure since it wasn't requested.
That said, I didn't want to paint myself into a corner either: the public subnets
already exist, and if this needs to take external traffic later, it's a
matter of pointing the task security group's ingress rule at an ALB's
security group instead of the VPC CIDR — not a rework of the module.

**I split the IAM setup into two roles instead of one.** ECS actually needs
two different kinds of permission here: the *execution* role, which is what
lets ECS itself pull the image and ship logs to CloudWatch, and the *task*
role, which is what the application gets at runtime. I used AWS's managed
`AmazonECSTaskExecutionRolePolicy` for the execution role rather than
hand-rolling it. That policy is well-tested and rewriting it myself would
add risk without adding any real safety. The task role I did write by hand,
and scoped it tightly: `s3:GetObject`/`PutObject` on the artifacts bucket's
objects, `s3:ListBucket` on the bucket itself, nothing else, no wildcard
resources. I also added a condition on `aws:SourceAccount` in the assume-role
policy, mostly out of habit — it closes off the cross-account "confused
deputy" scenario where another account's ECS tasks could theoretically
assume this role.

**The ECS service ignores changes to its own task definition.** This one's
deliberate and easy to miss if you're just skimming the file. Terraform owns
the surrounding infrastructure here, the cluster, the network, the IAM
roles, the log group — but a CI/CD pipeline (see the sibling `PE_CICD` repo)
is what actually ships new image tags, via new task-definition revisions.
Without `ignore_changes = [task_definition]`, every `terraform apply` would
quietly roll the service back to whatever's hardcoded in
`var.container_image`, undoing whatever the pipeline just deployed. This
keeps the two systems from fighting each other.

**I took the S3 bucket a bit further than "just turn on versioning."** Since
it's holding model artifacts, I added server-side encryption (AES256), a
public-access block as a defense-in-depth measure, blocks public ACLs or
policies even if one ever gets misapplied by accident and a lifecycle rule
that expires noncurrent versions after 90 days. Every training run producing
a new artifact version adds up in storage cost over time if nothing ever
ages out, and old experiment iterations aren't something I need to keep
forever.

## Running it

```bash
terraform init
terraform validate
terraform plan -var-file=terraform.tfvars.example 
```

I actually ran `init` and `validate` locally against this before calling it
done — `validate` passes clean with no warnings. Applying for real would
need AWS credentials with permission to create VPC/ECS/S3/IAM resources, but
that's not something this exercise needed; `validate` only checks syntax and
internal consistency once `init` has pulled the providers down.
