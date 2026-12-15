try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional; environment variables still work
    pass

import uvicorn

from backend.app.main import create_app

app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
