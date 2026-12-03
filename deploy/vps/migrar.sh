# Serviço migracao: papéis e bancos, depois as migrações do RaPA como dono das tabelas.
# Roda depois do ambiente.sh (ponto de entrada da imagem, com RAPA_COMO_DONO=1).
set -eu
python /etc/rapa/preparar_banco.py
exec python -m rapa.control.db.migrate --url "$RAPA_OWNER_DATABASE_URL"
