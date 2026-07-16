from fastapi import FastAPI

app = FastAPI(title="pe-cicd-service")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/")
def root() -> dict:
    return {"service": "pe-cicd-service"}
