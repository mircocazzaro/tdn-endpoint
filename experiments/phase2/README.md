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

## Passo 2: dare un contenuto agli endpoint e provare il caso decisivo

`site_files.py` (già eseguito, il suo output è in `generated/`) produce, per la federazione *decisive* (2 siti) e *base*
(3 siti): dati e mapping Ontop di ogni sito, ontologia, catalogo, profilo di federazione, query e federazione di
riferimento. Per rigenerarli serve la Fase 1 (`python experiments/phase2/site_files.py`, dal tuo PC).

```bash
cd ~/hdn-exp/tdn-endpoint && git pull
cd experiments/phase2
./smoke.sh decisive A B --only J01_decisive     # solo la query decisiva
./smoke.sh decisive A B                         # le 3 query della federazione decisiva
```

`smoke.sh` copia i file nei container, costruisce il database DuckDB di ogni sito, installa mapping, ontologia, catalogo,
profilo e livello di disclosure (L6), avvia Ontop, registra gli endpoint in Central ed esegue le query con il protocollo v1.
Il risultato di ogni query viene confrontato con l'oracolo indipendente della Fase 1 e salvato in `results/results_<federazione>.json`
(risultato, tempi, tuple scambiate per endpoint).

Quando un passo fallisce lo script si ferma: incolla le ultime righe dell'errore.

## Passo 3: tutte le federazioni

Oltre a *decisive* (3 query) e *base* (34 query), `site_files.py` genera:

| Federazione | Contenuto | Cosa mostra |
|---|---|---|
| `duplicates` | la base con righe ripetute nelle tabelle di un sito | il conteggio conta soluzioni, non righe |
| `vertical` | un sito ha le operazioni dei pozzi, l'altro la geologia (5 query) | il join passa dallo stesso pozzo, senza profilo locale |
| `violating_A3a`, `_A3b_comparable`, `_A3b_leak`, `_A3c`, `_A4` | la base con **un'ipotesi violata** | **controllo negativo**: l'endpoint reale non ha il classificatore e non controlla A1–A4, quindi risponde comunque |

Nei controlli negativi il risultato conta come informazione: `oracle_violated` elenca le ipotesi che un classificatore avrebbe
rilevato, mentre il sistema reale non rifiuta nulla. Per la verticale i siti si chiamano O e G: `smoke.sh vertical O=ep-a G=ep-b`.

Tutte le federazioni in sequenza:

```bash
cd ~/hdn-exp/tdn-endpoint && git pull
cd experiments/phase2 && ./run_all.sh
```

### I controlli negativi che espongono la violazione
Le cinque federazioni con un'ipotesi violata hanno dato risposte uguali all'oracolo: la violazione era latente, perché nei
dati nessun identificatore compare in due siti. `violating_A3a_collision` costruisce il caso che conta: i siti A e C non
prefissano i loro pozzi e entrambi hanno un pozzo `x1`, che per il grafo globale è un'unica entità e per i siti sono due pozzi
diversi. Il conteggio dei pozzi di esplorazione fa 9 sul grafo globale e 10 sommando i siti; le coppie (scopo, giorni) di `x1`
si combinano solo nel grafo globale. Un sistema senza controllo delle ipotesi risponde 10, senza avvisare.

## Fasi 3-4: HDN contro OBDF

OBDF = Ontop su Dremio (connettore ARP per DuckDB dell'UNIBZ) sopra copie degli stessi file DuckDB dei tre siti, con la stessa ontologia di HDN.
Dremio espone lo schema `hdn` con i nomi di tabella dei siti, ogni tabella `SELECT * FROM A UNION ALL ... B ... C` (la tabella replicata `company` da un solo sito).
`phase34.sh <federazione>` configura gli endpoint, copia i DuckDB, crea le viste, avvia Ontop su Dremio e misura HDN (v1 da Central) e OBDF a turno:
latenza (riscaldamento + ripetizioni), tuple e byte che escono dai siti, uguaglianza con l'oracolo. Dettagli in `run_obdf.py`.

Sul server (una volta: `DREMIO_PASSWORD` in `.env`, `git pull` di entrambi i repo):

```bash
cd ~/hdn-exp/tdn-endpoint/experiments/phase2
docker compose build central && ./obdf/obdf.sh build     # compila il connettore (serve internet)
docker compose up -d
./obdf/obdf.sh probe base A B C                          # prova: Dremio vede i tre DuckDB?
./phase34.sh base --only J01_decisive --repeat 3         # prova veloce
./phase34.sh base --repeat 10
./phase34.sh base_x100 --repeat 10
```
