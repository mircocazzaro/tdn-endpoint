# Registro degli esperimenti HDN

Ultimo aggiornamento: 23 dicembre 2026. Il registro è diviso per fase: per ognuna cosa è stato fatto, che numeri sono usciti,
cosa è stato scoperto, cosa **non** è stato verificato e dove stanno i file. I numeri sono quelli dei file di risultati; quando
una cosa non è stata verificata lo dico.

## Definizione delle fasi (come l'ha stabilita l'utente)

| Fase | Cosa mostra | Stato |
|---|---|---|
| 1 | Correttezza formale ("unit test"), fuori da HDN: algoritmo su un prototipo indipendente | **chiusa** |
| 2 | Le stesse query dentro HDN, con endpoint reali in Docker | **chiusa** (con limiti, vedi sotto) |
| 3–4 | Stessi risultati della Fase 2, ma con **latenza** e **quantità di dati che escono** dai siti | in preparazione |
| 5 | Prestazioni temporali di HDN a scale diverse (NPD) | da fare |
| 5bis | Un altro dataset (LUBM), possibilmente alla scala massima della Fase 5, con prestazioni comparabili | da fare |

Il controllo con Ontop (centralizzato) non è una fase: è un controllo nostro. Per ora si raccolgono numeri; i grafici dopo.

---

## Preparazione (prima della Fase 1)

* **Central v1** (repo `central-tdn`, branch `hdn-v1-central`, commit `bea7d93`): Central invia la query madre una sola volta,
  gli endpoint rispondono con le componenti che hanno pianificato, Central le fonde, rifà i join (anche tra siti) e valuta il resto
  dell'algebra. Scelta per ogni query/analytics/Compose tra percorso **v1** e percorso **legacy** (`HDN_DEFAULT_EXECUTION`).
  Gli endpoint che rispondono ancora nel formato storico sono esclusi in v1 e la pagina dice perché. Nessun troncamento: se un
  limite scatta il run si ferma con un errore. Ispettore del piano (stile EXPLAIN ANALYZE) sotto ogni risultato v1 e in una pagina propria.
* Test: 70 in Central, tutti verdi tranne uno preesistente su Windows (`node --check` da stdin). Verificato con risposte **simulate**,
  non con endpoint reali (questo è stato fatto poi, in Fase 2).
* `experiments/` creata. NPD clonato in modo sparse (5,8 MB invece di 537), LUBM (`lubm4obda`) clonato, nessun dataset generato.

---

## Fase 1: correttezza dell'algoritmo su casi controllati

**Cartella:** `experiments/phase1/` (README dettagliato). **Cosa è:** verificare che il piano (classificatore + esecutore)
dia lo stesso risultato della query sul grafo globale, su piccole federazioni NPD.

**Cosa è stato fatto**

* **Prototipo:** copia del prototipo del capo (`hdn-federation-lab` v2, JavaScript) con 5 patch (`engine/engine.patch`). L'originale non è toccato.
* **Riferimento indipendente (oracolo, Python + RDFLib):** applica le mapping alle tabelle, applica l'ontologia per
  **materializzazione** (non per riscrittura), valuta in SPARQL. Non scompone né classifica; un test controlla che non usi PerfectRef né componenti.
* **Ontologia:** frammento DL-Lite estratto da `npd-v2-ql.owl`: 19 assiomi positivi e 3 disgiunzioni, sul vocabolario
  pozzi/società/campi. Escluse 2 inclusioni di ruolo (l'engine non le gestisce).
* **Federazioni:** 2–3 siti con poche decine di fatti, dati inventati con i nomi veri di NPD. Pozzi locali al sito (prefisso `A:`, `B:`), società condivise, livello di riferimento replicato.

**Numeri**

| Prova | Esito |
|---|---|
| Casi scritti a mano | **56 su 56** (aggregati 19, join tra siti 7, locali 7, verticale 5, ipotesi violate 5, vuoti 4, filtri 3, unioni 2, duplicati 2, regressioni 2) |
| Caso decisivo (società 9: esplorazione in A, sviluppo in B) | globale {5, 6, 9}; locale {5, 6}; piano {5, 6, 9} |
| Casuali con seed fissi (12 × 500) | **6.000 su 6.000** (3.580 con ontologia, 2.002 con aggregato; in 1.753 l'esecuzione locale sbaglia) |
| Federazioni casuali con un'ipotesi violata (4 × 300) | **1.200 su 1.200 rifiutate**, ipotesi identiche a quelle dell'oracolo, nessuna certificazione locale |
| Test di mutazione (rompere il prototipo di proposito) | 9 modifiche, **tutte colte** |
| Test automatici | 17 su 17 |

**Cosa è stato scoperto**

* **P3:** aggregati su riscritture la cui variabile di testa è stata unificata contavano un valore `undefined` in più
  (`COUNT(DISTINCT)` 2 invece di 1). Corretto; dopo P5 il percorso non è più raggiunto.
* **P4:** overflow dello stack su prodotti cartesiani grandi (`Math.min(...array)`). Corretto con cicli.
* **P5 (la più importante): semantica dei conteggi con ontologia.** Il prototipo sommava le molteplicità dei disgiunti della
  riscrittura (`COUNT(*)` di 8 pozzi: 104). La sez. 6.5 del report (pag. 27) prescrive `mult(q, sat(G))` e **Ontop 5.3.0 la
  segue** (8): vedi "Controllo con Ontop". Corretto valutando la query originale sui grafi saturati. Esempio dei farmaci: 2, non 4.
* Il report (36 pagine su 59; mancano le sezioni 8–10: NOT EXISTS, MINUS, OPTIONAL, casi d'uso) ammette entrambe le semantiche
  (pag. 28 e 31): la domanda al capo sulla semantica è stata **risolta con il dato di Ontop**. Il report dice di essere stato redatto da Claude.
* Per gli assiomi **esistenziali** ("ogni pozzo ha un operatore") il report stesso lascia la semantica aperta: gli individui anonimi non si contano; nei nostri dati non si presenta.

**Cosa NON è stato verificato:** il codice di HDN (si verifica il prototipo); dati veri e scala; inclusioni di ruolo, OPTIONAL, EXISTS,
sottoquery, BIND, property path; i difetti trovati nel prototipo sono da riferire al capo.

**Errori del mio harness trovati e corretti:** riduzione dei casi che confondeva i risultati (id duplicati), aggregati su zero
soluzioni (SPARQL §18.5 dà una riga, RDFLib zero), arrotondamento a 3 decimali delle medie locali (tolleranza 0,002), aspettative scritte su dati che coincidevano per caso.

**File:** `phase1/README.md`, `phase1/results/` (riepiloghi; i file per-seed da 47 MB non sono versionati), `phase1/cases/`.

---

## Controllo con Ontop (non è una fase)

Per decidere quale semantica dei conteggi con ontologia ha il sistema di riferimento ho eseguito le stesse query su **Ontop 5.3.0**
centralizzato (DuckDB, WSL, Java 17): `phase1/ontop_check/`, numeri in `phase1/results/ontop_check.json`.

* Ontop coincide con l'oracolo in **tutti i confronti** (15 query, compreso l'esempio dei farmaci: 2, non 4), con ontologia
  completa e con i soli assiomi di saturazione. Una query (`avg_days`, in saturazione) è andata in timeout; la run senza ontologia si è bloccata (caso banale, scartato).
* Prima di P5 il prototipo dava 104, 1.775, 78, 68, 53, 4; dopo P5 coincide su tutte.
* Limiti: un solo piccolo database, una versione di Ontop.

---

## Fase 2: HDN con endpoint reali

**Cartella:** `experiments/phase2/` (branch `experiments-phase2` del repo dell'endpoint, ultimo commit `aed0bdb`).

**Ambiente (server `exa.dei.unipd.it`, condiviso):** Docker Compose, progetto `hdnexp`, rete privata `hdnexp_net`, un Central + 3 endpoint
(4 CPU / 8 GB ciascuno), nessuna porta pubblica tranne Central su 127.0.0.1. Il compose di produzione di Central (tunnel ssh) **non** è usato.
Per ogni federazione `smoke.sh` costruisce il database DuckDB di ogni sito, installa mapping Ontop, ontologia, catalogo (una query = un template), profilo di federazione e livello (L6), avvia Ontop, registra gli endpoint, esegue le query con il protocollo v1 e le confronta con l'oracolo.

**Numeri:** 10 federazioni, 50 query, **48 uguali all'oracolo**; nessun errore.

| Federazione | Query | Uguali all'oracolo | Dove la locale sbaglia |
|---|---|---|---|
| decisive (2 siti) | 3 | 3 | 3 |
| base (3 siti) | 34 | 34 | 14 |
| duplicates | 1 | 1 | 0 |
| vertical (O, G) | 5 | 5 | 3 |
| 5 con un'ipotesi violata (latente) | 5 | 5 | 5 |
| `violating_A3a_collision` | 2 | **0** | 2 |

* **Caso decisivo sul sistema vero:** `J01` → `v1==global: True`, `local==global: False` (la società 9 si ritrova solo ricomponendo).
* **Controllo negativo che espone la violazione:** due siti senza prefisso hanno un pozzo `x1`. Globale: `COUNT(*)` = **9**, sistema reale = **10**; le coppie (scopo, giorni) perdono le due combinazioni tra siti di `x1`. **Nessun errore né avviso.** Il prototipo di Fase 1 rifiuterebbe questa federazione.
* I cinque controlli negativi "latenti" hanno dato risposte giuste: nei dati nessun identificatore compare in due siti. Non dimostrano nulla sull'utilità dei controlli.
* **Latenza (indicativa, esecuzioni singole, dati minuscoli):** mediana ~170 ms a query (116–305 ms; prima query a freddo ~1 s). Central impiega <2 ms per l'algebra; il resto del suo tempo (35–107 ms) è validazione delle risposte; il grosso è l'attesa degli endpoint.
* **Dati scambiati:** mediana 8 tuple per query, massimo 30 (somma sui siti).

**Cosa è stato scoperto (limiti dell'endpoint)**

1. **Non controlla le ipotesi A1–A4** (nessun classificatore): con identificatori in collisione sbaglia in silenzio.
2. **Il profilo è per predicato:** un atomo di classe (`?c a Company`) è un atomo `rdf:type`, quindi non si può dire "pozzi locali, società condivise". 5 casi non esprimibili (`L05`, `L07`, `Z03`, `Z04`, `DV03`). Si risolve facendo indicare al profilo il tipo oltre al predicato.
3. **Il livello di riferimento viaggia da ogni sito** invece che da uno solo (sez. 5.2 del report): fino a 30 tuple in `L04`, `J05`, `G12`.
4. **Il database DuckDB scritto da `duckdb` 1.5.6 è leggibile dal driver JDBC 1.1.3** dell'endpoint (provato): nessun problema di compatibilità.
5. Nel container manca `uploads/level.duckdb` (escluso da `.dockerignore`): senza, l'endpoint è a L0 e rifiuta tutto. Lo creo dallo script di setup.

**Non girati (8 su 56):** 5 non esprimibili (punto 2), `G08` (la mediana non è SPARQL), 2 casi di regressione del prototipo (`E01`, `E02`).

**Cosa NON è stato verificato:** dati minuscoli (3 siti, poche decine di fatti); tempi non ripetuti; "locale" è il modello dell'oracolo e non una misura sugli endpoint reali; nessuno dei 6.000 casi casuali è stato girato sul sistema vero.

**File:** `phase2/README.md`, `phase2/results/` (`results_<federazione>.json`, `phase2_summary.json`, `phase2_queries.csv`), `phase2/generated/`.

---

## Fase 3–4: HDN contro OBDF (in preparazione)

**Disegno (deciso dall'utente):** le stesse query della Fase 2, con la stessa federazione (3 siti, ciascuno con lo stesso DuckDB e gli stessi dati) e
la stessa ontologia, ma risposte da **OBDF = Ontop su Dremio** (Dremio con il connettore ARP per DuckDB dell'UNIBZ). Si deve mostrare che HDN risponde
allo stesso modo, in meno tempo e facendo uscire meno dati, misurati sia in tuple sia in byte.

* Dremio 24.1 (l'unica versione su cui il connettore funziona, come annotato nel suo `pom.xml`), costruito dal sorgente in `phase2/obdf/Dockerfile.dremio`; container nostro nel
  progetto `hdnexp`, nessuna porta pubblicata.
* Schema virtuale `hdn` con gli stessi nomi di tabella dei siti; ogni tabella è `SELECT * FROM A UNION ALL B UNION ALL C`. **Eccezione:** lo strato di riferimento (`company`),
  replicato in ogni sito (A3(c)), si legge da UN sito; l'unione delle repliche conterebbe ogni compagnia tre volte.
* Mapping: quello dei siti con i nomi di tabella qualificati e senza il segmento del sito negli IRI dei pozzi (la vista unione non ha la colonna del sito; gli id portano già il sito, A3(a)).
  Il confronto normalizza lo stesso segmento.
* File DuckDB: copie byte per byte dei file degli endpoint (DuckDB ammette un solo processo che apre il file, e gli endpoint lo tengono aperto).
* Dati in uscita: HDN = tuple e byte delle risposte dei siti a Central; OBDF = righe e byte letti da Dremio dalle sorgenti (`rows_scanned`, `bytes_scanned` del record del job,
  una corsa in più non cronometrata per query). I DuckDB sono incorporati, quindi non c'è un tratto di rete da contare; i byte di Dremio sono la dimensione in memoria (Arrow), non sul filo.
* Latenza: tempo di chiamata, riscaldamento e ripetizioni, i due sistemi a turno.
* Strumenti: `phase2/obdf/{Dockerfile.dremio,obdf_files.py,setup_dremio.py,obdf.sh}`, `phase2/run_obdf.py`, `phase2/phase34.sh`. Il confronto "HDN originale" e il database centralizzato
  della prima versione del piano sono stati tolti.

**Stato:** scritto, non ancora eseguito (Docker non è attivo in locale). Si parte da una prova con i tre DuckDB visti da Dremio (`obdf.sh probe`); da verificare: il nome dello schema che
Dremio dà alle tabelle DuckDB, le colonne di `sys.jobs_recent`, il percorso del driver JDBC di Dremio, le maiuscole dei nomi di colonna in Ontop.

---

## Decisioni e questioni aperte

* Semantica dei conteggi con ontologia: **risolta** (sez. 6.5 + Ontop). Assiomi esistenziali: aperta nel report.
* Da dire al capo: i due difetti del prototipo (P3, P4) e la divergenza tra il prototipo e la sez. 6.5 (P5).
* Proposte di modifica all'endpoint, non fatte: profilo che indichi il tipo oltre al predicato; livello di riferimento letto da un solo sito; controllo delle ipotesi.
* Pubblicazione: il codice del capo (`boss_planner_code`, `phase1/engine`) e il PDF della teoria non vanno su GitHub.

## Dove sta cosa

| Cosa | Dove |
|---|---|
| Central v1 | repo `central-tdn`, branch `hdn-v1-central` (`bea7d93`) |
| Esperimenti, Fase 2, harness | repo `tdn-endpoint`, branch `experiments-phase2` (`aed0bdb`), cartella `experiments/` |
| Fase 1 (riepiloghi) | `experiments/phase1/` (i file con il codice del capo non sono versionati) |
| Server | `exa.dei.unipd.it`, `~/hdn-exp/` (progetto Docker `hdnexp`) |
