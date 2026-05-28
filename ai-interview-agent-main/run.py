"""Entry: uvicorn app.main:app --reload"""

import uvicorn

from app.bootstrap_model_cache import apply_model_cache_env

if __name__ == "__main__":
    apply_model_cache_env()
    uvicorn.run("app.main:app", host="0.0.0.0", port=8765, reload=True)
