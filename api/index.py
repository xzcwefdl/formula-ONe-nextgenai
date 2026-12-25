"""Точка входа для Vercel: все адреса сайта приходят сюда (см. vercel.json). На своём компьютере не используется."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server


class handler(server.Handler):
    https = True
    ip_header = "X-Real-IP"          # адрес посетителя записывает сам Vercel, подделать его нельзя
