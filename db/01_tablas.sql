-- Esquema de la base de datos "carreteras": tablas (PostgreSQL 16, SQL estándar, sin PostGIS).
-- Documentación: ../docs/base_de_datos.md
-- Ficheros: 01_tablas (este), 02_vistas, 03_inie (../docs/indice_inie.md), 04_prediccion (../docs/modelo_prediccion.md).
-- Se ejecutan en ese orden solo la primera vez que arranca el contenedor db (volumen db-data vacío).
--
-- Todo cuelga del tramo de 1 km (tramos_definitiva):
--
--   municipios N ─ carretera_municipio ─ N carreteras 1 ─ N tramos_definitiva
--                                                              │
--        ┌──────────────────────┬──────────────────────┬───────┴──────────────┬──────────────────────┐
--   inversion_tramo N:M     accidentes N:1        obra_tramo N:M         aforos N:1            tramos_definitiva_ign
--   (importe repartido)                                                  (y tramos_definitiva.aforo_id:  (trozos del GPKG
--        │                                              │                 aforo del que sale su IMD)       que forman el km)
--   inversiones                                    obras_activas
--
-- Las inversiones, accidentes, obras y aforos NO se relacionan con carreteras ni municipios: su carretera y su
-- municipio se sacan siempre a través del tramo (tramo -> carretera; tramo -> municipio con carretera_municipio).

-- ------------------------------------------------------------------ esquema
-- Todas las tablas y vistas van en el esquema "Carreteras_Coruña" (app/config.py: ESQUEMA).
-- El search_path del usuario apunta a él, así DBeaver y psql encuentran las tablas sin escribir el esquema.
CREATE SCHEMA IF NOT EXISTS "Carreteras_Coruña";
ALTER ROLE CURRENT_USER SET search_path TO "Carreteras_Coruña", public;
SET search_path TO "Carreteras_Coruña";

-- ------------------------------------------------------------------ municipios
-- Los 93 concellos de la provincia (concellos_centroides.csv).
CREATE TABLE municipios (
    municipio_id integer PRIMARY KEY,         -- código INE del municipio (15001 = Abegondo)
    nombre       text    NOT NULL UNIQUE,
    lat          numeric(8, 5) NOT NULL,      -- centro de población: mediana de los portales del IGN
    lon          numeric(8, 5) NOT NULL
);

-- ------------------------------------------------------------------ carreteras
-- Las 655 carreteras con código del IGN.
CREATE TABLE carreteras (
    carretera_id serial PRIMARY KEY,
    codigo       text   NOT NULL UNIQUE,        -- DP-7402, AC-552, N-550, AG-11...
    titular      text,                          -- titular principal (el de más km): Estado, Comunidad Autónoma, Diputación...
    clase        text,                          -- Carretera convencional, Autovía, Autopista... (la de más km)
    orden        text,                          -- Primer / Segundo / Tercer orden... (el de más km)
    longitud_km  numeric(9, 3) NOT NULL,        -- suma de sus tramos en la provincia (dos calzadas en autovías)
    n_tramos     integer NOT NULL,              -- nº de tramos de 1 km (tramos_definitiva)
    pk_inicio    numeric(8, 3),                 -- primer y último hito kilométrico del IGN en la provincia
    pk_fin       numeric(8, 3)
);

-- N:M carreteras <-> municipios. Cada fila es una racha de tramos seguidos de una carretera dentro de un
-- municipio: los tramos n_tramo = tramo_desde..tramo_hasta de esa carretera están en ese municipio.
-- (Una carretera que sale y vuelve a entrar en un municipio tiene varias filas con ese municipio.)
CREATE TABLE carretera_municipio (
    carretera_id integer NOT NULL REFERENCES carreteras (carretera_id) ON DELETE CASCADE,
    municipio_id integer NOT NULL REFERENCES municipios (municipio_id) ON DELETE CASCADE,
    tramo_desde  integer NOT NULL,
    tramo_hasta  integer NOT NULL,
    PRIMARY KEY (carretera_id, tramo_desde),
    CHECK (tramo_hasta >= tramo_desde)
);
CREATE INDEX carretera_municipio_municipio_idx ON carretera_municipio (municipio_id);

-- ------------------------------------------------------------------ tramos de 1 km
-- Cada carretera dividida en tramos de 1 km (carreteras 1 ─ N tramos_definitiva). El último tramo de cada
-- carretera mide lo que sobre (5,6 km -> 5 tramos de 1 km + 1 de 0,6 km). Los atributos del IGN son los del
-- tramo del IGN que más metros aporta a ese km. Lo rellena app (carga/red.py y carga/trafico.py).
CREATE TABLE tramos_definitiva (
    tramo_id        serial  PRIMARY KEY,
    carretera_id    integer NOT NULL REFERENCES carreteras (carretera_id) ON DELETE CASCADE,
    n_tramo         integer NOT NULL,           -- 1, 2, 3... dentro de la carretera (empieza en el km n_tramo - 1)
    calzada         text,                       -- Única / Duplicada o superior (con sentido: media IMD por calzada en autovías)
    sentido         text,                       -- Doble / Único
    longitud_m      numeric(10, 1) NOT NULL,    -- 1000 salvo el último tramo de la carretera
    pk_estimado     numeric(8, 3),              -- media de los PK de los tramos del IGN, ponderada por metros
    -- tráfico
    aforo_id        integer,                    -- aforo del que sale la IMD (FK más abajo; null si no hay)
    imd             integer,                    -- veh/día; 500 nominal si la carretera no tiene aforos
    nivel           text CHECK (nivel IN ('Muy alto', 'Alto', 'Medio', 'Bajo', 'Muy bajo')),
    metodo          text CHECK (metodo IN ('aforo en el tramo', 'aforo más cercano', 'media de la carretera', 'sin aforo')),
    UNIQUE (carretera_id, n_tramo)
);

-- Trozos del GPKG (fid de rt_tramo_vial) que forman cada tramo de 1 km: con ellos app dibuja el tramo.
-- Un trozo que cruza el límite de un km está en los dos; principal = el km donde tiene más metros.
CREATE TABLE tramos_definitiva_ign (
    tramo_id  integer NOT NULL REFERENCES tramos_definitiva (tramo_id) ON DELETE CASCADE,
    fid_gpkg  bigint  NOT NULL,                 -- fid de la fila en red_viaria.gpkg (la geometría no está en la BD)
    metros    numeric(10, 1) NOT NULL,          -- metros de ese trozo que caen en este km
    principal boolean NOT NULL,
    PRIMARY KEY (tramo_id, fid_gpkg)
);
CREATE INDEX tramos_definitiva_ign_fid_idx ON tramos_definitiva_ign (fid_gpkg);

-- ------------------------------------------------------------------ inversiones
-- Una fila por actuación: contratos oficiales (BOP, BOE, TED...) y datos ampliados (prensa, Plan Único...).
-- Los datos "oficiales" son los de tipo_fuente 'Boletín oficial / contratación pública' o 'Plataforma de Contratación'.
CREATE TABLE inversiones (
    inversion_id   serial PRIMARY KEY,
    tipo_fuente    text NOT NULL,
    fuente         text,
    fecha          date,             -- fecha de publicación; null si la fuente solo da el año (ver ejercicio)
    ejercicio      integer NOT NULL, -- año de la inversión
    importe_eur    numeric(14, 2),   -- euros
    -- cómo se ha repartido entre los tramos (inversion_tramo):
    --   pk = los tramos de su carretera entre los PK que cita; carretera = todos los tramos de su carretera;
    --   municipio = todos los tramos de sus municipios; ninguno = sin tramos (contratos estatales, sin ubicación)
    reparto        text NOT NULL CHECK (reparto IN ('pk', 'carretera', 'municipio', 'ninguno')),
    url            text
);
CREATE INDEX inversiones_tipo_fuente_idx ON inversiones (tipo_fuente);
CREATE INDEX inversiones_ejercicio_idx   ON inversiones (ejercicio);

-- N:M inversiones <-> tramos_definitiva, con el importe repartido a partes iguales entre los tramos
-- (5 M€ en una carretera de 5 tramos = 1 M€ por tramo).
CREATE TABLE inversion_tramo (
    inversion_id integer NOT NULL REFERENCES inversiones (inversion_id) ON DELETE CASCADE,
    tramo_id     integer NOT NULL REFERENCES tramos_definitiva (tramo_id) ON DELETE CASCADE,
    importe_eur  numeric(16, 4),                -- importe_eur de la inversión / nº de tramos (null si no hay importe)
    PRIMARY KEY (inversion_id, tramo_id)
);
CREATE INDEX inversion_tramo_tramo_idx ON inversion_tramo (tramo_id);

-- ------------------------------------------------------------------ obras activas
-- Obras activas de la DGT (DATEX II). Todas son obras (roadworks) en estado activo.
CREATE TABLE obras_activas (
    obra_id            serial PRIMARY KEY,
    pk_desde           numeric(8, 3),   -- km de inicio y fin; su orden da el sentido de la obra (municipio desde -> hasta)
    pk_hasta           numeric(8, 3),
    lat_desde          numeric(10, 7),  -- coordenadas de inicio y fin que da la DGT
    lon_desde          numeric(10, 7),
    lat_hasta          numeric(10, 7),
    lon_hasta          numeric(10, 7),
    inicio             timestamptz,
    fin                timestamptz
);

-- N:M obras_activas <-> tramos_definitiva: tramos de su carretera entre pk_desde y pk_hasta.
CREATE TABLE obra_tramo (
    obra_id  integer NOT NULL REFERENCES obras_activas (obra_id) ON DELETE CASCADE,
    tramo_id integer NOT NULL REFERENCES tramos_definitiva (tramo_id) ON DELETE CASCADE,
    PRIMARY KEY (obra_id, tramo_id)
);
CREATE INDEX obra_tramo_tramo_idx ON obra_tramo (tramo_id);

-- ------------------------------------------------------------------ accidentes (incidencias)
-- Accidentes con víctimas de la DGT (microdatos 2022-2024). La DGT no da coordenadas:
-- se sitúan en su carretera con el PK y los hitos kilométricos del IGN (tramo_id/lat/lon vacíos si no se puede).
CREATE TABLE accidentes (
    accidente_id    serial  PRIMARY KEY,
    id_dgt          integer NOT NULL,           -- ID_ACCIDENTE de la DGT (se repite entre años)
    anio            integer NOT NULL,
    mes             integer NOT NULL CHECK (mes BETWEEN 1 AND 12),   -- la DGT no publica el día del mes
    dia_semana      text,
    hora            integer CHECK (hora BETWEEN 0 AND 23),
    tramo_id        integer REFERENCES tramos_definitiva (tramo_id) ON DELETE SET NULL,  -- tramo de 1 km donde cae
    via_dgt         text,                       -- vía según la DGT: código de carretera o calle ("No inventariada"...)
    km              numeric(8, 3),
    lat             numeric(9, 6),              -- posición estimada en la carretera (null si no se puede situar)
    lon             numeric(9, 6),
    tipo_accidente  text,
    fallecidos      integer NOT NULL DEFAULT 0, -- a 30 días
    heridos_graves  integer NOT NULL DEFAULT 0,
    heridos_leves   integer NOT NULL DEFAULT 0,
    vehiculos       integer,
    UNIQUE (anio, id_dgt)
);
CREATE INDEX accidentes_tramo_idx ON accidentes (tramo_id);

-- ------------------------------------------------------------------ tráfico
-- Aforos de tráfico publicados (datos/datos_trafico): tramos del Ministerio (Red del Estado, 2022)
-- y estaciones de la Xunta (Rede Autonómica, 2025). La Deputación no publica aforos.
CREATE TABLE aforos (
    aforo_id     serial  PRIMARY KEY,
    tramo_id     integer REFERENCES tramos_definitiva (tramo_id) ON DELETE SET NULL,  -- tramo de 1 km donde se mide
    fuente       text    NOT NULL CHECK (fuente IN ('Ministerio de Transportes', 'Xunta de Galicia')),
    anio         integer NOT NULL,
    pk_inicio    numeric(8, 3) NOT NULL,        -- Ministerio: inicio y fin del tramo; Xunta: PK de la estación (inicio = fin)
    pk_fin       numeric(8, 3) NOT NULL,
    imd          integer NOT NULL,              -- intensidad media diaria (vehículos/día, ambos sentidos)
    pct_pesados  numeric(4, 1)                  -- % de camiones y autobuses
);
CREATE INDEX aforos_tramo_idx ON aforos (tramo_id);

ALTER TABLE tramos_definitiva
    ADD CONSTRAINT tramos_definitiva_aforo_id_fkey FOREIGN KEY (aforo_id) REFERENCES aforos (aforo_id) ON DELETE SET NULL;
CREATE INDEX tramos_definitiva_aforo_idx ON tramos_definitiva (aforo_id);
