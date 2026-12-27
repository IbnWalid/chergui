#!/usr/bin/env bash
# Prépare Wazuh pour le labo, UNE fois (relancer ne change rien si tout existe) :
#  1. certificats TLS (autorité locale + un certificat par composant) dans certs/ ;
#  2. mots de passe aléatoires dans secrets/wazuh.env, empreintes bcrypt dans
#     secrets/internal_users.yml.
# Rien de tout cela n'est versionné (.gitignore) et le script n'affiche aucun secret.
# Pourquoi pas l'outil officiel wazuh-certs-generator : il télécharge un script
# à l'exécution ; openssl, déjà présent, fait la même chose de façon lisible.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
INDEXER_IMAGE=wazuh/wazuh-indexer:4.14.11
SUBJECT_BASE="/OU=Wazuh/O=Chergui-lab/C=FR"   # doit suivre lab/wazuh/wazuh.indexer.yml

# --- 1. Certificats -----------------------------------------------------------
issue() {  # issue NOM CN SAN USAGE
    local name=$1 cn=$2 san=$3 usage=$4
    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "certs/$name-key.pem" 2>/dev/null
    openssl req -new -key "certs/$name-key.pem" -subj "/CN=$cn$SUBJECT_BASE" -out "certs/$name.csr"
    openssl x509 -req -in "certs/$name.csr" -CA certs/root-ca.pem -CAkey certs/root-ca-key.pem \
        -CAcreateserial -days 825 -sha256 -out "certs/$name.pem" 2>/dev/null \
        -extfile <(printf 'basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=%s\n%s' \
            "$usage" "${san:+subjectAltName=$san}")
    rm "certs/$name.csr"
}

if [[ ! -f certs/root-ca.pem ]]; then
    mkdir -p certs
    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out certs/root-ca-key.pem 2>/dev/null
    openssl req -x509 -new -key certs/root-ca-key.pem -sha256 -days 825 \
        -subj "/CN=Chergui lab root CA$SUBJECT_BASE" -out certs/root-ca.pem
    issue wazuh.indexer   wazuh.indexer   "DNS:wazuh.indexer"                           "serverAuth,clientAuth"
    issue admin           admin           ""                                            "clientAuth"
    issue wazuh.manager   wazuh.manager   "DNS:wazuh.manager"                           "serverAuth,clientAuth"
    issue wazuh.dashboard wazuh.dashboard "DNS:wazuh.dashboard,DNS:localhost,IP:127.0.0.1" "serverAuth,clientAuth"
    rm -f certs/root-ca.srl
    # L'autorité n'a plus à signer : sa clé privée ne sert plus, on la supprime.
    rm certs/root-ca-key.pem
    chmod 0644 certs/*.pem
    chmod 0600 certs/*-key.pem
    echo "Certificats créés dans lab/wazuh/certs/"
else
    echo "Certificats déjà présents : inchangés"
fi

# --- 2. Mots de passe ---------------------------------------------------------
# Lettres et chiffres aléatoires + « Aa1.- » : respecte la politique de l'API Wazuh
# (majuscule, minuscule, chiffre, symbole) sans caractère qui casse YAML ou sed.
new_password() {
    printf '%s%s' "$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 24)" 'Aa1.-'
}
bcrypt() {  # empreinte calculée par l'outil officiel de l'indexeur ; mot de passe passé par l'environnement
    # OPENSEARCH_JAVA_HOME : hash.sh ne trouve pas seul le JDK embarqué de l'image.
    PASSWORD_TO_HASH=$1 docker run --rm -e PASSWORD_TO_HASH \
        -e OPENSEARCH_JAVA_HOME=/usr/share/wazuh-indexer/jdk --entrypoint bash "$INDEXER_IMAGE" -c \
        '/usr/share/wazuh-indexer/plugins/opensearch-security/tools/hash.sh -p "$PASSWORD_TO_HASH"' \
        2>/dev/null | tail -n 1
}

if [[ ! -f secrets/wazuh.env ]]; then
    mkdir -p secrets
    indexer_password=$(new_password)
    dashboard_password=$(new_password)
    api_password=$(new_password)
    admin_hash=$(bcrypt "$indexer_password")
    dashboard_hash=$(bcrypt "$dashboard_password")
    [[ $admin_hash == \$2* && $dashboard_hash == \$2* ]] || { echo "Échec du calcul des empreintes bcrypt" >&2; exit 1; }
    cat > secrets/internal_users.yml <<YAML
---
# Généré par lab/wazuh/init.sh (labo Chergui). Utilisateurs internes de l'indexeur.
_meta:
  type: "internalusers"
  config_version: 2
admin:
  hash: "$admin_hash"
  reserved: true
  backend_roles:
  - "admin"
  description: "Administrateur (labo Chergui)"
kibanaserver:
  hash: "$dashboard_hash"
  reserved: true
  description: "Compte de service du tableau de bord (labo Chergui)"
YAML
    cat > secrets/wazuh.env <<ENV
# Généré par lab/wazuh/init.sh. Connexion au tableau de bord : admin / INDEXER_PASSWORD.
INDEXER_PASSWORD=$indexer_password
DASHBOARD_PASSWORD=$dashboard_password
API_PASSWORD=$api_password
ENV
    chmod 0600 secrets/*
    echo "Mots de passe créés dans lab/wazuh/secrets/ (non versionné)"
else
    echo "Mots de passe déjà présents : inchangés"
fi

# --- 3. Propriétaire des fichiers lus par les conteneurs ------------------------
# L'indexeur et le tableau de bord tournent sous l'uid 1000 et lisent des fichiers en
# 0600. Si votre uid est différent, ils ne démarrent pas (« permission denied »).
# Un conteneur jetable, sans réseau et avec la seule capacité CHOWN, les leur donne :
# pas de sudo, aucun contenu lu, et le mode 0600 est conservé.
CONTAINER_UID=1000
to_give=()
for file in certs/{wazuh.indexer,wazuh.dashboard,admin}-key.pem secrets/internal_users.yml; do
    [[ $(stat -c %u "$file") == "$CONTAINER_UID" ]] || to_give+=("$file")
done
if ((${#to_give[@]})); then
    mounts=()
    for file in "${to_give[@]}"; do mounts+=(-v "$PWD/$file:/give/$(basename "$file")"); done
    docker run --rm --network none --user 0 --cap-drop ALL --cap-add CHOWN "${mounts[@]}" \
        --entrypoint sh "$INDEXER_IMAGE" -c "chown $CONTAINER_UID /give/*"
    echo "Propriétaire ajusté (uid $CONTAINER_UID) pour ${#to_give[@]} fichier(s) lus par les conteneurs"
fi
