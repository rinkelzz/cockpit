"""Gemeinsame Testumgebung – wird vor allen Testdateien geladen."""
import os
import tempfile

os.environ["CKP_DATA_DIR"] = tempfile.mkdtemp()
os.environ["CKP_ADMIN_PASSWORD"] = "admin-passwort"
os.environ["CKP_PUBLIC_URL"] = "https://doku.example.de"
os.environ["CKP_SCHEDULER"] = "0"
os.environ["CKP_UPDATE_CHECK"] = "0"
os.environ["CKP_SELF_RESTART"] = "0"
os.environ["CKP_KDF_ITERATIONS"] = "1000"  # Tests: schnell statt sicher
os.environ["CKP_HTTP_ACCESS"] = "1"  # TestClient spricht http – die Sperre wird in test_security_review.py eigens geprüft
