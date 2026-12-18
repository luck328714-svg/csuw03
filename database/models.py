from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, JSON
from database.connection import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    full_name = Column(String(100), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), default="user", nullable=False)      # admin | user
    status = Column(String(20), default="pending", nullable=False) # active | pending | disabled
    created_at = Column(DateTime, default=datetime.utcnow)

class ToolRecord(Base):
    """
    全實驗室共享實驗數據紀錄表
    每週加入的任何工具所計算之紀錄皆統一存放在此，實現共享與範本重用
    """
    __tablename__ = "tool_records"

    id = Column(Integer, primary_key=True, index=True)
    tool_id = Column(String(50), index=True, nullable=False)
    title = Column(String(200), nullable=False)
    creator_name = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    parameters = Column(JSON, nullable=True)
    results = Column(JSON, nullable=True)
    notes = Column(Text, nullable=True)
