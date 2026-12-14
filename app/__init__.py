# app/__init__.py
from flask import Flask
from sqlalchemy import inspect, text
from app.config import Config
from app.extensions import db, migrate, login_manager

def create_app(test_config=None):
    app = Flask(__name__)
    
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.config.get('TESTING') and (not app.secret_key or app.secret_key == 'change-me-in-production' or len(app.secret_key) < 32):
        raise RuntimeError('SECRET_KEY 환경변수에 32자 이상의 무작위 비밀값을 설정해주세요. 기본 키로는 서비스를 실행하지 않습니다.')
    
    # 확장 모듈 초기화
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    
    # 블루프린트 등록
    from app.routes.auth import auth_bp
    app.register_blueprint(auth_bp)
    
    # 메인 블루프린트 등록
    from app.routes import main_bp
    app.register_blueprint(main_bp)
    
    from app.routes.admin import admin_bp
    app.register_blueprint(admin_bp)
    
    from app.routes.content import content_bp
    app.register_blueprint(content_bp)

    from app.routes.voca import voca_bp
    app.register_blueprint(voca_bp)

    from app.routes.exam import exam_bp
    app.register_blueprint(exam_bp)

    from app.routes.story import story_bp
    app.register_blueprint(story_bp)

    from app.routes.village import village_bp
    app.register_blueprint(village_bp)

    from app.school_setup import register_school
    register_school(app)

    if (
        app.config.get('TESTING')
        or app.config.get('MAINTENANCE_ONLY')
        or not app.config.get('BOOTSTRAP_ON_START', True)
    ):
        return app

    with app.app_context():
        from app.models.notice import Notice
        from app.models.notice_attachment import NoticeAttachment
        from app.services.dashboard import ensure_dashboard_notices

        Notice.__table__.create(bind=db.engine, checkfirst=True)
        NoticeAttachment.__table__.create(bind=db.engine, checkfirst=True)
        ensure_dashboard_notices()

        table_names = set(inspect(db.engine).get_table_names())
        if {'levels', 'vocabularies'}.issubset(table_names):
            level_columns = {
                column['name']
                for column in inspect(db.engine).get_columns('levels')
            }
            if 'deleted_at' not in level_columns:
                with db.engine.begin() as connection:
                    connection.execute(text('ALTER TABLE levels ADD COLUMN deleted_at DATETIME'))

            from app.services.vocabulary_seed import sync_packaged_vocabulary

            sync_result = sync_packaged_vocabulary()
            app.logger.info('Packaged VOCA sync complete: %s', sync_result)

    return app
