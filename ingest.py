"""离线建库：python ingest.py（容器内跑，语料只读挂载）"""
from app.rag import build_index
if __name__ == "__main__":
    print("chunks:", build_index())
