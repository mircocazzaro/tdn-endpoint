# Fase 2: HDN con endpoint reali

Passo 1: l'ambiente (Central + 3 endpoint su una rete privata), senza dati.

```bash
cd ~/hdn-exp/tdn-endpoint/experiments/phase2
cp .env.example .env && nano .env          # imposta HDN_MANAGER_PASSWORD
docker compose config -q && echo "compose ok"
docker compose build                       # qualche minuto: scarica immagini e driver JDBC
docker compose up -d
docker compose ps
```

Verifica che i servizi rispondano (tutti da dentro i container, niente porte pubbliche):

```bash
docker compose exec ep-a python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/ontop/status/', timeout=5).read())"
docker compose exec ep-a python -c "import urllib.request as u; print(u.urlopen('http://ep-b:8000/ontop/status/', timeout=5).read())"
docker compose exec central python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/login/', timeout=5).status)"
```

Per spegnere e ripartire da zero (solo i nostri container e volumi, progetto `hdnexp`):

```bash
docker compose down -v
```
