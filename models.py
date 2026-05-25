import secrets
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text, ForeignKey, Boolean, text
from sqlalchemy.orm import declarative_base, relationship, sessionmaker, scoped_session
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

Base = declarative_base()


class Team(Base):
    __tablename__ = "teams"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    users = relationship("User", back_populates="team")


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(100), unique=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(20), nullable=False, default="user")  # admin, manager, user
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    must_change_password = Column(Boolean, default=True)
    api_key = Column(String(64), unique=True, nullable=False, default=lambda: secrets.token_hex(32))
    is_active = Column(Boolean, default=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    team = relationship("Team", back_populates="users")
    sessions = relationship("Session", back_populates="user")
    insights = relationship("Insight", back_populates="user")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_id(self):
        return str(self.id)


class Session(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    source_file = Column(String(500), unique=True)
    start_time = Column(DateTime)
    end_time = Column(DateTime)
    task_summary = Column(Text)
    domain = Column(String(50))
    model = Column(String(100))
    cwd = Column(String(500))
    status = Column(String(20), default="completed")
    user_prompts_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="sessions")
    metrics = relationship("Metric", back_populates="session", cascade="all, delete-orphan")


class Metric(Base):
    __tablename__ = "metrics"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    key = Column(String(100), nullable=False)
    value = Column(Float, nullable=False)
    session = relationship("Session", back_populates="metrics")


class Insight(Base):
    __tablename__ = "insights"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    period = Column(String(20))
    insight_type = Column(String(50), nullable=False)
    message = Column(Text, nullable=False)
    severity = Column(String(10), default="info")
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="insights")


class Badge(Base):
    __tablename__ = "badges"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    badge_id = Column(String(50), nullable=False)
    unlocked_at = Column(DateTime, default=datetime.utcnow)


class Streak(Base):
    __tablename__ = "streaks"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    streak_type = Column(String(50), nullable=False)
    current_count = Column(Integer, default=0)
    best_count = Column(Integer, default=0)
    last_date = Column(String(10))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(50), nullable=False)
    target_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    detail = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


def init_db(db_path="coach.db"):
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    _migrate(engine)
    session_factory = sessionmaker(bind=engine)
    session = scoped_session(session_factory)
    _seed_admin(session)
    return session


def _migrate(engine):
    """Add columns that may be missing from older DBs."""
    import sqlite3
    with engine.connect() as conn:
        result = conn.execute(text("PRAGMA table_info(sessions)"))
        cols = {row[1] for row in result}
        if "user_prompts_json" not in cols:
            conn.execute(text("ALTER TABLE sessions ADD COLUMN user_prompts_json TEXT DEFAULT '[]'"))
            conn.commit()


def _seed_admin(db_session):
    """Create default admin user on first run."""
    admin = db_session.query(User).filter_by(username="admin").first()
    if not admin:
        admin = User(username="admin", role="admin", must_change_password=True)
        admin.set_password("admin123")
        db_session.add(admin)
        db_session.commit()
