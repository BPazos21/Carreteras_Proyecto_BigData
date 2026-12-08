# Carreteras de A Coruña: inversión, tráfico, incidencias, índice y predicción

Mapa web de la red de carreteras de la provincia de A Coruña dividida en **tramos de 1 km**. Cada tramo reúne la inversión registrada, el tráfico (IMD), los accidentes con víctimas y las obras activas. Sobre esos datos se calculan dos análisis: el **Índice de Necesidad de Intervención Estatal (INIE)** y un **modelo de Machine Learning** que estima la inversión de cada tramo.

## Requisitos

- **Docker** con Docker Compose v2 ([Docker Desktop](https://www.docker.com/products/docker-desktop/) en Windows y macOS). No hace falta instalar Python, GDAL ni PostgreSQL: todo va dentro de los contenedores.
- **Git** para clonar el repositorio.
- **Conexión a internet**: la primera vez se descargan las imágenes de Docker (~1 GB) y la web carga Leaflet desde una CDN.
- **Puertos libres**: `8080` (web) y `5432` (PostgreSQL). Si ya tienes un PostgreSQL instalado en el 5432, páralo o cambia el puerto en `docker-compose.yml`.
- Unos **4 GB de RAM** libres para Docker durante la primera carga.

## Instalación

```bash
git clone <url-del-repositorio>
cd ProyectoBigData
cp .env.example .env             # opcional: credenciales de la BD (sin .env se usan los valores por defecto)
docker compose up -d --build     # la primera vez construye la imagen y carga la BD: unos minutos
docker compose ps                # cuando app salga "healthy", abrir http://localhost:8080
```

En Windows (PowerShell) el `cp` es `Copy-Item .env.example .env`.

## Uso

```bash
docker compose up -d --build     # arranca los 3 contenedores: db, app y web (la 1ª vez carga la BD, unos minutos)
# abrir http://localhost:8080                 pestaña Inversión
#      http://localhost:8080/#trafico         Tráfico
#      http://localhost:8080/#incidencias     Incidencias
#      http://localhost:8080/#indice          Índice (INIE por tramo y por carretera)
#      http://localhost:8080/#prediccion      Predicción (orientativo)
# base de datos en DBeaver: localhost:5432, BD y usuario "carreteras", esquema "Carreteras_Coruña" (ver docs/base_de_datos.md)
docker compose down              # para todo (los datos de la BD y el modelo entrenado se conservan)
```

## Estructura

```
ProyectoBigData/
├── README.md               este documento
├── docker-compose.yml      los 3 contenedores (db, app, web) y los volúmenes db-data y modelos
├── .env.example            plantilla de credenciales de la BD (copiar como .env, que no se sube a git)
├── nginx.conf              configuración del contenedor web
├── docs/
│   ├── base_de_datos.md    tablas, relaciones, vistas, DBeaver y consultas de ejemplo
│   ├── indice_inie.md      el algoritmo INIE
│   ├── modelo_prediccion.md el modelo de Machine Learning y sus resultados
│   └── fuentes.md          de dónde sale cada dato y cómo se generan los CSV
├── datos/
│   ├── fuentes/            datos originales (solo lectura): ign/, dgt/, trafico/, inversion/
│   └── extraccion/         scripts que generan los CSV de tráfico y accidentes desde las fuentes públicas
├── db/                     esquema SQL, se aplica la primera vez que arranca db, en orden:
│   ├── 01_tablas.sql
│   ├── 02_vistas.sql
│   ├── 03_inie.sql         vista v_tramo_inie (el índice)
│   └── 04_prediccion.sql   tablas del modelo de predicción
├── app/                    paquete Python del contenedor app (ver "Código de app")
└── web/                    la web (Leaflet + leaflet.heat), servida por nginx
    ├── index.html          estructura de la página y de las 5 pestañas
    ├── css/estilos.css
    └── js/                 comun.js, una por pestaña (inversion, trafico, incidencias, indice, prediccion) e inicio.js
```

## Arquitectura: 3 contenedores

```
Navegador ── http://localhost:8080 ──► web (nginx)
                                         │  /          → web/ (index.html, css/, js/)
                                         │  /data/...  → reenvía a app:8000
                                         │  /api/...   → reenvía a app:8000
                                         ▼
                                       app (Python + GDAL + scikit-learn) ── SQL ──► db (PostgreSQL)
                                         ▲            │                                 ▲
                  lee en solo lectura:   │            └─► volumen "modelos"             │ DBeaver: localhost:5432
       datos/fuentes  (montada en /fuentes)               (modelo entrenado)
```

| Contenedor | Imagen | Puerto | Qué hace |
|---|---|---|---|
| `db` | `postgres:16-alpine` | `127.0.0.1:5432` (solo desde este PC) | Guarda los datos en el volumen `db-data`. La primera vez ejecuta `db/*.sql` |
| `app` | propia (`app/Dockerfile`: GDAL + psycopg2 + scikit-learn) | 8000, solo en la red interna | 1) Si la BD está vacía, carga los CSV y el GPKG. 2) Predice la inversión de cada tramo (entrena el modelo solo si no hay uno guardado). 3) Genera desde la BD los datos del mapa. 4) Los sirve por HTTP |
| `web` | `nginx:1.27-alpine` | `8080` | Sirve `web/` y reenvía `/data/` y `/api/` a `app` |

## Modelo de datos

Todo cuelga del **tramo de 1 km** (`tramos_definitiva`). Los municipios solo se relacionan con las carreteras (`carretera_municipio`), y las carreteras con sus tramos. Las inversiones (con el importe repartido a partes iguales entre sus tramos), los accidentes, las obras y los aforos **solo** se relacionan con los tramos. Detalle en [docs/base_de_datos.md](docs/base_de_datos.md).

## Pestañas de la web

- **Inversión**: mapa de calor de los euros repartidos por tramo, actuaciones oficiales y ampliadas, y red de fondo por titular (Estado, Xunta, Deputación).
- **Tráfico**: mapa de calor de vehículos·km y red coloreada por IMD. Las carreteras sin aforo público salen en gris discontinuo.
- **Incidencias**: un punto por accidente con víctimas (2022–2024) y por obra activa de la DGT. Al pulsarlo se ven sus datos. Incluye un filtro por año.
- **Índice**: el INIE (0–100). Con el mapa alejado se ve por carretera; desde el zoom 12, por tramo. Ver [docs/indice_inie.md](docs/indice_inie.md).
- **Predicción (orientativo)**: inversión que estima el modelo, comparada con la registrada (rojo = falta, azul = sobra), como mapa de calor y por tramo. **Es inversión histórica esperada, no necesidad técnica, y hoy el modelo no es fiable tramo a tramo.** Ver [docs/modelo_prediccion.md](docs/modelo_prediccion.md).

## Código de `app`

```
app/
├── __main__.py, servidor.py   arranque (python3 -m app) y servidor HTTP (/data/ y /api/)
├── config.py                  rutas de entrada, conexión y constantes
├── util.py                    utilidades comunes: registro, conexión, geometría, textos, municipios
├── etl/                       1. CSV + GPKG -> tablas de PostgreSQL               (python3 -m app.etl)
│   ├── red.py                   municipios, carreteras, tramos de 1 km y carretera_municipio
│   ├── inversiones.py           inversiones + inversion_tramo (limpieza en limpieza.py)
│   ├── obras.py, accidentes.py  incidencias, situadas en su tramo
│   └── trafico.py               aforos + IMD de cada tramo
├── analitica/prediccion/      2. modelo de ML -> prediccion_inversion   (python3 -m app.analitica.prediccion entrenar|predecir)
│   ├── datos.py                 variables de cada tramo
│   └── modelo.py                candidatos, validación por carretera, métricas y selección
├── exportar/                  3. tablas de PostgreSQL -> JSON de la web           (python3 -m app.exportar [carpeta])
│   ├── redes.py                 una sola pasada por el GPKG (forma de los tramos)
│   └── inversion.py, trafico.py, incidencias.py, indice.py, prediccion.py   una por pestaña
└── tests/                     pruebas (python3 -m unittest discover -v -s app/tests -t .)
```

Las importaciones entre módulos son **relativas** (`from ..config import GPKG`), así que el editor las encuentra abras la carpeta que abras. GDAL y scikit-learn solo están instalados en el contenedor, así que en el editor de Windows `from osgeo import ogr` puede salir subrayado aunque el código funcione.

## Operaciones habituales

```bash
docker compose logs -f app                           # ver qué hace app

# después de editar datos en DBeaver: regenerar el mapa desde la BD
curl -X POST http://localhost:8080/api/recalcular

# después de cambiar los CSV: vaciar las tablas, volver a cargarlas, predecir y regenerar el mapa
curl -X POST http://localhost:8080/api/recargar

# reentrenar el modelo de predicción con los datos actuales (y regenerar el mapa)
curl -X POST http://localhost:8080/api/reentrenar

# pruebas del modelo (con datos ficticios)
docker compose exec app python3 -m unittest discover -v -s app/tests -t .

# después de cambiar db/*.sql: hay que borrar el volumen (SE PIERDEN los datos de la BD)
docker compose down -v && docker compose up -d --build
```

`GET http://localhost:8080/api/estado` devuelve el número de filas de cada tabla.

## Antigüedad de los datos

La carga **no descarta ningún dato por su antigüedad**: todo lo que hay en los ficheros de `datos/fuentes/` se carga y se ve en la web, sea del año que sea. El criterio de los últimos 5 años solo se usó al **buscar** las fuentes (ver [docs/fuentes.md](docs/fuentes.md)).
