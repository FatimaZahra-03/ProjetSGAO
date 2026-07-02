#!/usr/bin/env python3
"""
SGAO — Gestion des utilisateurs Keycloak via API Admin
═══════════════════════════════════════════════════════
Usage :
  python3 infra/scripts/manage_users.py add    --username ali.benali --email ali@cid.ma --role EVALUATEUR_OPP --firstname Ali --lastname "Ben Ali"
  python3 infra/scripts/manage_users.py list
  python3 infra/scripts/manage_users.py delete --username ali.benali
  python3 infra/scripts/manage_users.py assign --username ali.benali --role CORDONATEUR_ETUDE_OPP
  python3 infra/scripts/manage_users.py revoke --username ali.benali --role EVALUATEUR_OPP

Prérequis :
  pip install requests
  Variables d'env : KEYCLOAK_URL, KEYCLOAK_REALM, KEYCLOAK_ADMIN, KEYCLOAK_ADMIN_PASSWORD
  (ou passer --kc-url, --kc-realm, --kc-admin, --kc-password)
"""
import argparse
import json
import os
import sys
import requests

# ── Rôles valides SGAO ───────────────────────────────────────────────────────
VALID_ROLES = [
    "DECISIONNAIRE_STRATEGIQUE",
    "VEILLEUR_OPPORTUNITE",
    "VALIDATEUR_BUDGETAIRE",
    "RESPONSABLE_OPP",
    "CORDONATEUR_ETUDE_OPP",
    "EVALUATEUR_OPP",
    "CADRE_ADMINISTRATIF",
]

# ── Mot de passe temporaire par défaut ───────────────────────────────────────
DEFAULT_TEMP_PASSWORD = "ChangeMe2025!"


class KeycloakAdmin:
    """Client minimal pour l'API Admin Keycloak."""

    def __init__(self, base_url: str, realm: str, admin_user: str, admin_pass: str):
        self.base_url = base_url.rstrip("/")
        self.realm    = realm
        self.token    = self._get_admin_token(admin_user, admin_pass)

    def _get_admin_token(self, user: str, password: str) -> str:
        url  = f"{self.base_url}/realms/master/protocol/openid-connect/token"
        resp = requests.post(url, data={
            "grant_type": "password",
            "client_id":  "admin-cli",
            "username":   user,
            "password":   password,
        }, timeout=10)
        resp.raise_for_status()
        return resp.json()["access_token"]

    @property
    def _headers(self):
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    @property
    def _realm_url(self):
        return f"{self.base_url}/admin/realms/{self.realm}"

    # ── Utilisateurs ────────────────────────────────────────────────────────

    def list_users(self):
        resp = requests.get(f"{self._realm_url}/users?max=200", headers=self._headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def get_user_by_username(self, username: str):
        resp = requests.get(
            f"{self._realm_url}/users?username={username}&exact=true",
            headers=self._headers, timeout=10
        )
        resp.raise_for_status()
        results = resp.json()
        return results[0] if results else None

    def create_user(self, username: str, email: str, firstname: str, lastname: str,
                    password: str = DEFAULT_TEMP_PASSWORD, temporary: bool = True):
        payload = {
            "username":      username,
            "email":         email,
            "firstName":     firstname,
            "lastName":      lastname,
            "enabled":       True,
            "emailVerified": True,
            "credentials": [{"type": "password", "value": password, "temporary": temporary}],
        }
        resp = requests.post(
            f"{self._realm_url}/users",
            headers=self._headers, json=payload, timeout=10
        )
        if resp.status_code == 409:
            print(f"  ⚠ L'utilisateur '{username}' existe déjà.")
            return self.get_user_by_username(username)["id"]
        resp.raise_for_status()
        # L'id est dans le header Location
        location = resp.headers.get("Location", "")
        user_id  = location.rstrip("/").split("/")[-1]
        print(f"  ✓ Utilisateur '{username}' créé (id={user_id})")
        return user_id

    def delete_user(self, username: str):
        user = self.get_user_by_username(username)
        if not user:
            print(f"  ✗ Utilisateur '{username}' introuvable.")
            return
        resp = requests.delete(
            f"{self._realm_url}/users/{user['id']}",
            headers=self._headers, timeout=10
        )
        resp.raise_for_status()
        print(f"  ✓ Utilisateur '{username}' supprimé.")

    # ── Rôles ────────────────────────────────────────────────────────────────

    def get_realm_role(self, role_name: str):
        resp = requests.get(
            f"{self._realm_url}/roles/{role_name}",
            headers=self._headers, timeout=10
        )
        resp.raise_for_status()
        return resp.json()

    def assign_role(self, user_id: str, role_name: str):
        role = self.get_realm_role(role_name)
        resp = requests.post(
            f"{self._realm_url}/users/{user_id}/role-mappings/realm",
            headers=self._headers, json=[role], timeout=10
        )
        resp.raise_for_status()
        print(f"  ✓ Rôle '{role_name}' assigné.")

    def revoke_role(self, user_id: str, role_name: str):
        role = self.get_realm_role(role_name)
        resp = requests.delete(
            f"{self._realm_url}/users/{user_id}/role-mappings/realm",
            headers=self._headers, json=[role], timeout=10
        )
        resp.raise_for_status()
        print(f"  ✓ Rôle '{role_name}' révoqué.")

    def get_user_roles(self, user_id: str):
        resp = requests.get(
            f"{self._realm_url}/users/{user_id}/role-mappings/realm",
            headers=self._headers, timeout=10
        )
        resp.raise_for_status()
        return [r["name"] for r in resp.json()]


# ── CLI ──────────────────────────────────────────────────────────────────────

def build_client(args) -> KeycloakAdmin:
    return KeycloakAdmin(
        base_url   = args.kc_url   or os.environ.get("KEYCLOAK_URL",              "http://localhost:8080"),
        realm      = args.kc_realm or os.environ.get("KEYCLOAK_REALM",            "sgao"),
        admin_user = args.kc_admin or os.environ.get("KEYCLOAK_ADMIN",            "admin"),
        admin_pass = args.kc_pass  or os.environ.get("KEYCLOAK_ADMIN_PASSWORD",   "admin123"),
    )


def cmd_add(kc: KeycloakAdmin, args):
    if args.role and args.role not in VALID_ROLES:
        print(f"Rôle invalide. Valeurs acceptées : {', '.join(VALID_ROLES)}")
        sys.exit(1)
    user_id = kc.create_user(
        username  = args.username,
        email     = args.email,
        firstname = args.firstname,
        lastname  = args.lastname,
        password  = args.password or DEFAULT_TEMP_PASSWORD,
        temporary = not args.permanent,
    )
    if args.role:
        kc.assign_role(user_id, args.role)
    print(f"\nMot de passe temporaire : {args.password or DEFAULT_TEMP_PASSWORD}")
    print("L'utilisateur devra le changer à la première connexion.")


def cmd_list(kc: KeycloakAdmin, args):
    users = kc.list_users()
    if not users:
        print("Aucun utilisateur dans le realm.")
        return
    print(f"\n{'USERNAME':<25} {'EMAIL':<30} {'RÔLES SGAO'}")
    print("─" * 80)
    for u in users:
        roles = kc.get_user_roles(u["id"])
        sgao_roles = [r for r in roles if r in VALID_ROLES]
        print(f"{u.get('username',''):<25} {u.get('email',''):<30} {', '.join(sgao_roles) or '—'}")


def cmd_delete(kc: KeycloakAdmin, args):
    kc.delete_user(args.username)


def cmd_assign(kc: KeycloakAdmin, args):
    if args.role not in VALID_ROLES:
        print(f"Rôle invalide. Valeurs acceptées : {', '.join(VALID_ROLES)}")
        sys.exit(1)
    user = kc.get_user_by_username(args.username)
    if not user:
        print(f"Utilisateur '{args.username}' introuvable.")
        sys.exit(1)
    kc.assign_role(user["id"], args.role)


def cmd_revoke(kc: KeycloakAdmin, args):
    if args.role not in VALID_ROLES:
        print(f"Rôle invalide. Valeurs acceptées : {', '.join(VALID_ROLES)}")
        sys.exit(1)
    user = kc.get_user_by_username(args.username)
    if not user:
        print(f"Utilisateur '{args.username}' introuvable.")
        sys.exit(1)
    kc.revoke_role(user["id"], args.role)


def main():
    parser = argparse.ArgumentParser(description="Gestion des utilisateurs SGAO dans Keycloak")
    parser.add_argument("--kc-url",   default=None)
    parser.add_argument("--kc-realm", default=None)
    parser.add_argument("--kc-admin", default=None)
    parser.add_argument("--kc-pass",  default=None)

    sub = parser.add_subparsers(dest="command", required=True)

    # add
    p_add = sub.add_parser("add", help="Créer un utilisateur")
    p_add.add_argument("--username",  required=True)
    p_add.add_argument("--email",     required=True)
    p_add.add_argument("--firstname", required=True)
    p_add.add_argument("--lastname",  required=True)
    p_add.add_argument("--role",      choices=VALID_ROLES, default=None)
    p_add.add_argument("--password",  default=None, help="Défaut : ChangeMe2025! (temporaire)")
    p_add.add_argument("--permanent", action="store_true", help="Mot de passe non temporaire")

    # list
    sub.add_parser("list", help="Lister les utilisateurs")

    # delete
    p_del = sub.add_parser("delete", help="Supprimer un utilisateur")
    p_del.add_argument("--username", required=True)

    # assign
    p_as = sub.add_parser("assign", help="Assigner un rôle")
    p_as.add_argument("--username", required=True)
    p_as.add_argument("--role",     choices=VALID_ROLES, required=True)

    # revoke
    p_rv = sub.add_parser("revoke", help="Révoquer un rôle")
    p_rv.add_argument("--username", required=True)
    p_rv.add_argument("--role",     choices=VALID_ROLES, required=True)

    args = parser.parse_args()

    try:
        kc = build_client(args)
    except Exception as e:
        print(f"Connexion à Keycloak impossible : {e}")
        sys.exit(1)

    dispatch = {
        "add":    cmd_add,
        "list":   cmd_list,
        "delete": cmd_delete,
        "assign": cmd_assign,
        "revoke": cmd_revoke,
    }
    dispatch[args.command](kc, args)


if __name__ == "__main__":
    main()