# Fuentes de datos

Todos los datos originales están en `datos/fuentes/`, montada en solo lectura en el contenedor `app` (`/fuentes`). Los scripts que generan los CSV de tráfico y de accidentes a partir de las fuentes públicas están en `datos/extraccion/`.

```
datos/
├── fuentes/
│   ├── ign/         red viaria del IGN (GeoPackage) y centros de los concellos
│   ├── dgt/         accidentes con víctimas y obras activas
│   ├── trafico/     aforos del Ministerio y de la Xunta
│   └── inversion/   inversiones oficiales y ampliadas
└── extraccion/      extraer_accidentes.py, extraer_aforos.py
```

**Antigüedad: criterio de búsqueda.** Al buscar las fuentes se eligieron datos de los últimos 5 años. La carga no aplica ningún límite: todo lo que hay en los ficheros se carga y se muestra.

## Red viaria del IGN

Carpeta `datos/fuentes/ign/`:

| Fichero | Qué es |
|---|---|
| `red_viaria.gpkg` | Redes de Transporte (RT) del IGN-CNIG, provincia de A Coruña ([Centro de Descargas del CNIG](https://centrodedescargas.cnig.es/)), **recortado** a lo que usa la carga (64 MB; el original ocupa 290 MB y no cabe en GitHub). Contiene dos capas: `rt_tramo_vial` (solo los 44.498 tramos con código de carretera, con los campos `nombre`, `titulard`, `clased`, `ordend`, `calzadad` y `sentidod`) y `rt_portalpk_p` (los 5.067 hitos kilométricos, para situar PK, y los 354.140 portales, para saber el municipio de cada tramo, con `id_vial`, `nombre`, `numero` y `tipoporpkd`). Se conservan los `fid` originales, que guarda la BD. Cómo regenerarlo desde el original: ver abajo |
| `concellos_centroides.csv` | Los 93 concellos: código INE, nombre y centro de población (mediana de sus portales del IGN) |
| `leeme_rt_prov_gpkg.txt`, `atributos_gpkg.csv` | Documentación del IGN: capas del GeoPackage y significado de cada atributo |

Sistema de referencia: ETRS89 en coordenadas geográficas (EPSG:4258).

### Recorte del GPKG

Descarga del CNIG el GeoPackage de Redes de Transporte de la provincia de A Coruña, guárdalo como `datos/fuentes/ign/red_viaria_completo.gpkg` (git lo ignora) y, desde la raíz del proyecto, con la imagen de `app` ya construida (`docker compose build app`):

```bash
docker run --rm -v "$(pwd)/datos/fuentes/ign:/d" mapa-calor-inversion-carreteras-app sh -c "
ogr2ogr -f GPKG /d/red_viaria.gpkg /d/red_viaria_completo.gpkg -nln rt_tramo_vial -preserve_fid \
  -sql \"SELECT fid, geom, nombre, titulard, clased, ordend, calzadad, sentidod FROM rt_tramo_vial WHERE nombre GLOB '[A-Z]*-[0-9]*'\"
ogr2ogr -f GPKG -update /d/red_viaria.gpkg /d/red_viaria_completo.gpkg -nln rt_portalpk_p -preserve_fid \
  -sql \"SELECT fid, geom, id_vial, nombre, numero, tipoporpkd FROM rt_portalpk_p WHERE tipoporpkd = 'Portal' OR (tipoporpkd = 'PK' AND nombre GLOB '[A-Z]*-[0-9]*')\""
```

Si cambias qué capas o campos lee `app/etl/red.py` o `app/exportar/`, hay que añadirlos aquí y regenerar el fichero.

## DGT: accidentes y obras

| Fichero | Filas | Qué es |
|---|---|---|
| `datos/fuentes/dgt/accidentes_dgt_acoruna_2022_2024.csv` | 5.257 | **Accidentes con víctimas** de la provincia entre 2022 y 2024 (microdatos de la DGT): fecha (año, mes, día de la semana, hora), carretera y punto kilométrico, tipo de accidente, víctimas a 30 días y condiciones (tiempo, luz, firme) |
| `datos/fuentes/dgt/dgt_obras_carreteras_acoruna_20261118.csv` | 20 | **Obras activas** de la DGT (DATEX II) el 18/11/2026, con carretera, PK, coordenadas de inicio y fin y afección al tráfico |

### Fuentes

- **Accidentes**: DGT, [Ficheros de microdatos de accidentes con víctimas](https://www.dgt.es/menusecundario/dgt-en-cifras/), años 2022, 2023 y 2024. Son los últimos publicados: el de 2024 es de noviembre de 2025. Cada fila del fichero de la DGT es un accidente con al menos un herido o fallecido en vía urbana o interurbana de España. Diccionario de campos: `Diccionario_Tabla_Accidentes.xlsx`, en la misma página.
- **Obras**: DGT, punto de acceso nacional de tráfico DATEX II (situaciones de tipo `roadworks` activas).

### Cómo se genera el CSV de accidentes

```bash
B=https://www.dgt.es/export/sites/web-DGT/.galleries/downloads/dgt-en-cifras
curl -o /tmp/dic.xlsx  $B/24h/Diccionario_Tabla_Accidentes.xlsx
curl -o /tmp/a22.xlsx  $B/24h/TABLA_ACCIDENTES_22.xlsx
curl -o /tmp/a23.xlsx  $B/24h/TABLA_ACCIDENTES_23.XLSX
curl -o /tmp/a24.xlsx  $B/publicaciones/Ficheros_microdatos_de_accidentalidad_con_victimas/TABLA_ACCIDENTES_24.XLSX
python datos/extraccion/extraer_accidentes.py /tmp/dic.xlsx /tmp/a22.xlsx /tmp/a23.xlsx /tmp/a24.xlsx datos/fuentes/dgt   # desde la raíz
```

- Se quedan los accidentes con `COD_PROVINCIA = 15` (A Coruña).
- Los códigos se traducen con el diccionario de la DGT ("4" → "Por alcance").
- El código de carretera se adapta al del IGN (`N-550a` → `N-550A`, `N-VI` → `N-6`). Los que no son carreteras ("No inventariada", "S/D", nombres de calles) quedan vacíos; el texto original se conserva en `carretera_dgt`.
- El script solo usa la librería estándar de Python: lee el `.xlsx` como ZIP + XML.

### Limitaciones de los datos de la DGT

- **No hay día del mes**: solo año, mes, día de la semana y hora.
- **No hay coordenadas.** El mapa sitúa cada accidente en su carretera con el punto kilométrico y los hitos kilométricos del IGN (ver [base_de_datos.md](base_de_datos.md)). Unos 2.800 accidentes tienen carretera y PK y se pueden situar. El resto, casi todos en calles urbanas, solo tienen municipio y no se dibujan, aunque están en la base de datos.
- **El municipio solo viene en los de 5.000 habitantes o más** (`municipio_ine`). En los más pequeños la DGT deja el código vacío.
- **Solo accidentes con víctimas**: los que solo causan daños materiales no se registran.

### Antigüedad

Se extrajeron los años 2022–2024 porque la búsqueda se limitó a los últimos 5 años. La carga no filtra por fecha: si se añaden ficheros de la DGT de 2021 o anteriores, sus accidentes se cargan y se ven igual que los demás.

## Tráfico (IMD)

La **IMD** (intensidad media diaria) es el número medio de vehículos que pasan al día por un punto de la carretera, sumando los dos sentidos. Es el dato que usan las administraciones para medir lo concurrida que está una vía.

| Fichero | Filas | Qué es |
|---|---|---|
| `datos/fuentes/trafico/aforos_estado_mitma_2022_acoruna.csv` | 201 tramos, 31 carreteras | **Red de Carreteras del Estado** (N-, A-, AP-, AC-1x, SC-, FE-). IMD 2022 por tramo de punto kilométrico (PK inicio–fin), con ligeros y pesados |
| `datos/fuentes/trafico/aforos_xunta_2025.csv` | 188 estaciones, 84 carreteras | **Rede Autonómica de Estradas** (AC-, AG-, CG-, VG-). IMD 2025 por estación de aforo, con su PK, el tramo que representa y el % de pesados |

### Fuentes

| Red | Organismo | Documento | Año |
|---|---|---|---|
| Estado | Ministerio de Transportes y Movilidad Sostenible | [Mapa de tráfico 2022](https://mapatrafico.transportes.gob.es/2022/), capa `tramos` del visor (`Visor/datos/GIS/tramos.js`) | 2022 (el visor más reciente publicado) |
| Xunta | Consellería de Vivenda e Planificación de Infraestruturas, Axencia Galega de Infraestruturas | [Memoria de aforos 2025](https://vivendaeinfraestruturas.xunta.gal/es/estradas/rede-autonomica/datos-trafico) (PDF), tablas resumen de estaciones permanentes, complementarias y móviles | 2025 |
| Deputación | Deputación da Coruña | **No publica aforos.** No se ha encontrado ningún dato público de IMD de la rede provincial (estradas DP-) | — |

La Xunta publica también "Afoxun", pero es un programa instalador para Windows (`setup.exe`), no un fichero de datos. No se ha usado.

### Cómo se generan los CSV

```bash
curl --compressed -o /tmp/tramos.js https://mapatrafico.transportes.gob.es/2022/Visor/datos/GIS/tramos.js
curl -o /tmp/memoria.pdf "https://vivendaeinfraestruturas.xunta.gal/documents/36303/59801/memoria-trafico-2025.pdf?version=1.0"
python datos/extraccion/extraer_aforos.py /tmp/tramos.js /tmp/memoria.pdf datos/fuentes/trafico   # desde la raíz del proyecto
```

- **Ministerio**: se quedan los tramos con provincia "A Coruña". El visor trae una fila por cada trozo de geometría, así que se quitan las filas repetidas. Los textos del visor vienen con doble codificación ("C├íceres") y se corrigen.
- **Xunta**: las tablas del PDF se leen con `pdftotext -table` (xpdf 4). Con `-layout` las columnas se mezclan entre filas y se asignaban tramos e IMD a la estación equivocada. Se guardan las carreteras AC-, AG-, CG- y VG-. Las AG/CG/VG que están fuera de la provincia se descartan al cargar la base de datos, porque su PK no cae en el tramo coruñés.
- El código de estación lleva el PK entre paréntesis: `AC-305(30)` es la AC-305 en el km 30. Las estaciones móviles traen además el PK exacto con decimales.

### Cómo se usan (contenedor `app`, ver [base_de_datos.md](base_de_datos.md))

Cada tramo de 1 km recibe una IMD:

1. **Aforo en el tramo**: el PK del tramo cae dentro de un tramo de aforo del Ministerio, o a menos de 1 km de una estación de la Xunta.
2. **Aforo más cercano**: si no, se usa la estación o tramo de aforo más cercano **en la misma carretera**.
3. **Media de la carretera**: la carretera tiene aforos, pero el tramo no tiene PK estimable.
4. **Sin aforo**: la carretera no tiene ningún aforo público (todas las DP- de la Deputación y algunas autonómicas y municipales). Se le asigna una **IMD nominal de 500 veh/día** y el nivel **"Muy bajo"**, y queda marcado como `sin aforo` para que se distinga de un dato medido.

### Limitaciones

- Los años no coinciden: Estado 2022 y Xunta 2025.
- La IMD de una estación representa su tramo entre dos cruces importantes. Extenderla a los tramos cercanos de la misma carretera es una aproximación, igual que hacen los mapas de tráfico oficiales.
- El valor de 500 veh/día de las carreteras sin aforo **no es un dato medido**: es una estimación de "tráfico muy bajo", según el criterio del proyecto.

## Inversión

Carpeta `datos/fuentes/inversion/`:

| Fichero | Filas | Qué es |
|---|---|---|
| `obras_contratos_carreteras_interurbanas_acoruna_20261018_20261118.csv` | 12 | **Datos oficiales**: contratos y expropiaciones publicados en BOP, BOE, TED y Contratos Públicos de Galicia entre el 18/10 y el 18/11/2026. |
| `inversiones_prensa_portais_acoruna_2025_2026.csv` | 563 | **Datos ampliados**: inversiones de 2025 y 2026 anunciadas fuera de los boletines oficiales (detalle más abajo). |

Solo se conservan los CSV procesados: las fuentes originales (HTML, JSON, XML, RSS, PDF, TXT) no las usa la carga. Cada fila de los CSV lleva la URL de su fuente en la columna `url`.

### Datos ampliados (`inversiones_prensa_portais_acoruna_2025_2026.csv`)

No hay ninguna fila inventada: cada una lleva la URL de su fuente.

| Fuente | Filas | Origen |
|---|---|---|
| Portal del Plan Único (POS+) de la Deputación | 462 | Obras de viario municipal (pistas, camiños, rúas, accesos, sendas) de los ejercicios 2025 y 2026, sacadas de `plan-unico.dacoruna.gal/<concello>/`. |
| Plan de Conservación de Vías Provinciais 2026 | 33 | Los 33 proyectos (grupos de concellos) aprobados en el pleno del 27/02/2026. Suman 12.242.041,22 €, que coincide con el total del acuerdo. |
| Proyectos DP aprobados en los plenos de 2026 | 20 | Refuerzos de firme, seguridad vial, sendas y ampliaciones en estradas provinciais. Se excluyen los que ya están en el CSV oficial. |
| Notas de prensa de la Xunta | 33 | Refuerzos de firme, sendas, variantes y autovías en estradas autonómicas. |
| Orzamentos da Xunta 2026 | 9 | Anualidad 2026 de los proyectos de la AXI territorializados en A Coruña. |
| Prensa local | 6 | Obras de la Deputación y plan de emergencia del Ministerio tras los temporales. |

Columnas añadidas respecto al CSV oficial:

- `tipo_fuente`: tipo de fuente de cada fila.
- `ejercicio`: año de la inversión.
- `importe_eur`: importe de la actuación.
- `importe_tipo`: si el importe es un presupuesto de proyecto, una licitación, una adjudicación, una cifra anunciada («preto de», «máis de»), una anualidad presupuestaria o una **estimación**. Las estimaciones son el contrato de 10 estradas de abril de 2026, repartido por km según los PK de la nota, y el resto del contrato de 5 estradas de 2025.
- `geo`: `carretera` o `concello`. Al cargar decide cómo se reparte el importe entre los tramos de 1 km (columna `reparto` de la BD: ver [base_de_datos.md](base_de_datos.md#inversion_tramo-reparto-de-cada-inversión-45162-filas)).

Limitaciones:

- Son inversiones **anunciadas o aprobadas**, no ejecutadas. Algunas pueden solaparse con contratos oficiales posteriores.
- Una nota de la Xunta no publica el importe del lote de la provincia, así que esa actuación aparece sin importe.
- El filtro de obras viarias del Plan Único se hace por palabras clave del título (pista, camiño, rúa, firme, aglomerado…). Se descartan explícitamente las obras de saneamiento, agua, edificios y equipamientos.

### Formato de los CSV

UTF-8 con BOM, separador `;` y CRLF, así que se abren directamente en Excel. Las cabeceras están en `snake_case` y sin tildes. Las fechas van en `AAAA-MM-DD` y las fechas con hora en `AAAA-MM-DDThh:mm:ss±hh:mm`, sin milisegundos. Los importes van con punto decimal. Las celdas vacías o con `-` quedan vacías.

Las columnas `municipios` y `carretera` pueden tener varios valores separados por comas (`"Cedeira, Cerdido, Valdoviño"`, `"DP-0812, DP-0803"`).
