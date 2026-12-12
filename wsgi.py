"""WSGI entry point: gunicorn wsgi:app"""
from wgi import create_app

app = create_app()
