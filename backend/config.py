import os
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:

    SECRET_KEY = 'hireme-secret-key-2024'

    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(BASE_DIR, 'instance', 'hireme.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    JWT_SECRET_KEY = 'hireme-jwt-secret-2024'
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=12)

    CACHE_TYPE = 'RedisCache'
    CACHE_REDIS_URL = 'redis://localhost:6379/0'
    CACHE_DEFAULT_TIMEOUT = 300

    CELERY_BROKER_URL = 'redis://localhost:6379/0'
    CELERY_RESULT_BACKEND = 'redis://localhost:6379/0'

    ADMIN_EMAIL = 'admin@hireme.com'
    ADMIN_PASSWORD = 'admin123'
    ADMIN_REPORT_EMAIL = 'admin@hireme.com'

    # MailHog — local email testing (no real credentials needed)
    MAIL_SERVER = 'localhost'
    MAIL_PORT = 1025
    MAIL_USE_TLS = False
    MAIL_USE_SSL = False
    MAIL_USERNAME = None
    MAIL_PASSWORD = None
    MAIL_DEFAULT_SENDER = ('HireMe Placement Portal', 'admin@hireme.com')