"""进程内共享状态：单一存储实例，避免重复建连。"""

from . import db

store = db.create_store()
