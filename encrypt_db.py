"""
Script de chiffrement/déchiffrement de leads.db pour GitHub Actions.
Utilise Fernet (cryptographie symétrique) avec une clé stockée en secret GitHub.
"""
import sys
import base64
from cryptography.fernet import Fernet
from pathlib import Path


def encrypt_database(db_path: str, key: str, output_path: str):
    """Chiffre la base de données avec la clé fournie."""
    # Convertir la clé en bytes Fernet
    fernet = Fernet(key.encode())

    # Lire le fichier DB
    with open(db_path, 'rb') as f:
        data = f.read()

    # Chiffrer
    encrypted = fernet.encrypt(data)

    # Écrire le fichier chiffré
    with open(output_path, 'wb') as f:
        f.write(encrypted)

    print(f"✅ Base de données chiffrée: {db_path} → {output_path}")
    print(f"   Taille originale: {len(data)} bytes")
    print(f"   Taille chiffrée: {len(encrypted)} bytes")


def decrypt_database(encrypted_path: str, key: str, output_path: str):
    """Déchiffre la base de données avec la clé fournie."""
    # Convertir la clé en bytes Fernet
    fernet = Fernet(key.encode())

    # Lire le fichier chiffré
    with open(encrypted_path, 'rb') as f:
        encrypted = f.read()

    # Déchiffrer
    decrypted = fernet.decrypt(encrypted)

    # Écrire le fichier déchiffré
    with open(output_path, 'wb') as f:
        f.write(decrypted)

    print(f"✅ Base de données déchiffrée: {encrypted_path} → {output_path}")
    print(f"   Taille: {len(decrypted)} bytes")


def generate_key():
    """Génère une nouvelle clé Fernet."""
    key = Fernet.generate_key()
    print(f"🔑 Clé générée (à stocker dans GitHub Secret DB_ENCRYPTION_KEY):")
    print(key.decode())
    return key.decode()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python encrypt_db.py generate                    # Génère une clé")
        print("  python encrypt_db.py encrypt <key>               # Chiffre leads.db")
        print("  python encrypt_db.py decrypt <key>               # Déchiffre leads.db.encrypted")
        sys.exit(1)

    command = sys.argv[1]

    if command == "generate":
        generate_key()

    elif command == "encrypt":
        if len(sys.argv) < 3:
            print("❌ Erreur: clé manquante")
            sys.exit(1)

        key = sys.argv[2]
        db_path = "leads.db"
        output_path = "leads.db.encrypted"

        if not Path(db_path).exists():
            print(f"❌ Erreur: {db_path} n'existe pas")
            sys.exit(1)

        encrypt_database(db_path, key, output_path)

    elif command == "decrypt":
        if len(sys.argv) < 3:
            print("❌ Erreur: clé manquante")
            sys.exit(1)

        key = sys.argv[2]
        encrypted_path = "leads.db.encrypted"
        output_path = "leads.db"

        if not Path(encrypted_path).exists():
            print(f"❌ Erreur: {encrypted_path} n'existe pas")
            sys.exit(1)

        decrypt_database(encrypted_path, key, output_path)

    else:
        print(f"❌ Commande inconnue: {command}")
        sys.exit(1)
