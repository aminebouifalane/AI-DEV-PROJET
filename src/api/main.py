from fastapi import FastAPI

app = FastAPI(title="Agent DB API")


@app.get("/health")
def health_check():
    return {"status": "ok"}
