from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_jwt_extended import JWTManager
from flask_caching import Cache
from flask_cors import CORS
from flask_mail import Mail

db = SQLAlchemy()
login_manager = LoginManager()
jwt = JWTManager()
cache = Cache()
cors = CORS()
mail = Mail()