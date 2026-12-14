from .api import create_app

app = create_app()   # starts even without an API key; calls that need Claude answer 503 with a clear message
