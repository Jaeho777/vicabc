# app/extensions.py
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate

# 확장 객체 초기화
db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
login_manager.login_view = 'auth.login'

@login_manager.user_loader
def load_user(user_id):
    from app.models.user import User
    from app.services.school_security import enabled, session_is_valid
    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None
    if user and enabled() and not session_is_valid(user):
        return None
    return user
