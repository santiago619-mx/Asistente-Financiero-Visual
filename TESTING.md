# Pruebas del Asistente Financiero Visual

Este documento define cómo verificar la app antes de publicarla o de cambiar el
modelo. Combina pruebas automáticas, una matriz manual de condiciones reales,
medición de latencia/FPS, auditoría de accesibilidad y una plantilla de
consentimiento.

> **Regla de oro:** ninguna prueba justifica arriesgar dinero, privacidad o
> integridad física. Usa denominaciones bajas o réplicas de entrenamiento, un
> lugar privado, buena luz y, si manipulas efectivo, hazlo con acompañante.

## Registro de la prueba

Completa una fila por ejecución. Sin estos datos, un resultado no es
reproducible.

| Campo | Valor |
| --- | --- |
| Fecha y hora | |
| Persona que prueba | |
| Versión de la app (`APP.version` y `CACHE_VERSION`) | |
| Modelo (`sha256` de `model.json` o “sin modelo”) | |
| Dataset y fecha de entrenamiento | |
| Dispositivo y sistema operativo | |
| Navegador y versión | |
| Cámara (trasera/frontal, resolución) | |
| Tamaño de pantalla y orientación | |
| Lector de pantalla / voz del sistema | |
| Red (Wi-Fi, 4G, offline) | |
| Iluminación (lux aproximados o descripción) | |
| Resultado global (pasa/falla/con observaciones) | |

## 1. Comprobaciones automáticas

Ejecuta desde la raíz del proyecto en PowerShell:

```powershell
cd C:\Users\santi\OneDrive\Documents\IA\proyecto

# Node.js 18+
node --version

# Sintaxis de todos los módulos y del service worker
Get-ChildItem js\*.js, escripts.js, service-worker.js | ForEach-Object {
  node --check $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "Error de sintaxis en $($_.Name)" }
}

# JSON válido
Get-Content manifest.json -Raw | ConvertFrom-Json | Out-Null
Get-Content model\model-config.json -Raw | ConvertFrom-Json | Out-Null

# Referencias locales, imports y assets
node tools\check-references.cjs

# Scripts de entrenamiento (no ejecuta TensorFlow, solo compila sintaxis)
Get-ChildItem training\scripts\*.py | ForEach-Object {
  python -m py_compile $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "Error de sintaxis en $($_.Name)" }
}

# Notebook válido y celdas de código compilables (sin magics de Colab)
node tools\check-notebook.cjs training\Asistente_Financiero_Visual_Entrenamiento.ipynb
```

Resultado esperado: todos los comandos terminan con código 0 y sin excepciones.
`check-references.cjs` informa cualquier `src`, `href`, `import`, `url()` o
`CORE_ASSETS` que apunte a un archivo inexistente.

### Servidor local

```powershell
python -m http.server 8000 --bind 127.0.0.1
```

Abre <http://127.0.0.1:8000/>. No uses `file://`: los módulos ES, `fetch` y el
service worker no funcionan así. En el teléfono, usa HTTPS o un túnel.

### Consola y red

En DevTools → Console, con la app recién cargada:

- [ ] No hay excepciones no controladas.
- [ ] No hay 404 de fuentes, iconos, módulos, `model.json` o shards.
- [ ] El service worker se registra sin error.
- [ ] `[AFV] Modelo listo: backend webgl, entrada 320×320` aparece si hay modelo.
- [ ] Si no hay modelo, el aviso se explica y la demo funciona.

En DevTools → Application:

- [ ] Manifest válido, nombre, iconos 192/512 y `start_url`.
- [ ] Service worker activo con scope `./`.
- [ ] Cachés `afv-v1.0.0-6-static` y, si hay modelo, `afv-v1.0.0-6-model`.
- [ ] No hay cachés de versiones anteriores después de activar una nueva.

### Auditoría automática de accesibilidad

Opcional, con Chrome instalado:

```powershell
npx --yes @axe-core/cli http://127.0.0.1:8000 --exit
```

si la herramienta no está disponible, usa Lighthouse (DevTools → Lighthouse →
Accessibility) y revisa que no haya violaciones críticas. axe no sustituye la
prueba con lector de pantalla.

## 2. Pruebas de PWA y offline

### Primera carga

1. Borra datos del sitio (DevTools → Application → Clear storage).
2. Recarga con red y espera 5 segundos.
3. Comprueba que el service worker está activo y que la caché estática contiene
   `index.html`, CSS, módulos, fuentes, iconos y `vendor/tf.min.js`.

### Sin conexión

1. Con la app cargada y el modelo en estado `Listo`, activa **Network → Offline**.
2. Recarga.
3. Esperado: la app abre, muestra el banner “Sin conexión”, la demo funciona y
   la cámara real sigue detectando si el modelo estaba cacheado.
4. Si el modelo nunca se cargó, la demo debe funcionar y la cámara debe mostrar
   un aviso claro, no una pantalla en blanco.

### Actualización

1. Cambia algo visible y sube `CACHE_VERSION` en `service-worker.js`.
2. Publica o sirve de nuevo.
3. Recarga dos veces (la primera instala el worker nuevo, la segunda activa).
4. Esperado: aparece “Hay una nueva versión disponible”; al pulsar
   **Actualizar**, la página se recarga una vez y muestra el cambio.
5. Comprueba que las cachés viejas se eliminaron.

### Instalación

- [ ] Chrome Android muestra “Instalar app” o el menú “Agregar a pantalla de
      inicio”.
- [ ] iOS Safari permite “Agregar a pantalla de inicio” y abre en modo
      standalone.
- [ ] Los atajos del manifest abren Ajustes y Guía.
- [ ] El icono maskable no queda recortado en Android.

## 3. Cámara, modelo y errores

| ID | Caso | Cómo reproducir | Resultado esperado |
| --- | --- | --- | --- |
| E1 | Permiso denegado | Bloquea la cámara para el sitio y pulsa Iniciar | Alerta “Permiso de cámara bloqueado”, instrucciones y botón de demo |
| E2 | Sin cámara | Desconecta la webcam o usa un equipo sin cámara | Alerta “No hay una cámara disponible”; demo disponible |
| E3 | Cámara ocupada | Abre una videollamada y pulsa Iniciar | Alerta “La cámara está ocupada” con pasos para cerrar apps |
| E4 | Contexto inseguro | Abre `http://IP-LAN:8000` | Aviso de HTTPS/localhost; no se intenta getUserMedia |
| E5 | Modelo ausente | Renombra `model/model.json` y recarga | Estado “Sin modelo”, aviso, demo funcional y enlace a entrenamiento |
| E6 | Modelo corrupto | Reemplaza `model.json` por `{}` y recarga | Estado de error, consola con detalle, demo funcional |
| E7 | Modelo incompatible | Cambia `input.type` a un valor incorrecto | Error controlado, sin bucle infinito; se puede reintentar |
| E8 | Cámara desconectada | Con la cámara activa, detén la pista desde el sistema | Alerta “La cámara se detuvo”, botones Reintentar/Demo |
| E9 | Cámara congelada | Tapa la cámara o simula un frame fijo | Alerta tras ~3.4 s, con cooldown; no repite cada frame |
| E10 | Inferencia falla | Fuerza un error en `detector.detect` en una copia de prueba | Tras 8 errores se detiene y muestra alerta; no congela la UI |
| E11 | Voz no disponible | Navegador sin `speechSynthesis` | La app sigue con texto y regiones vivas; controles de voz deshabilitados |
| E12 | Voz desactivada | Apaga “Voz de la app” | No habla la app; los anuncios siguen en `#live-polite` y en pantalla |
| E13 | Volumen 0 | Baja el volumen a 0 y prueba voz | No se oye, pero no se rompe la cola; el valor persiste al recargar |
| E14 | Vibración no soportada | Navegador sin `navigator.vibrate` | No hay error; la app sigue funcionando |
| E15 | Cambio de cámara | Pulsa el botón de cambiar cámara | Reinicia el tracking, anuncia el cambio y no duplica detecciones |

## 4. Matriz funcional de detección

Marca cada celda como `P` (pasa), `F` (falla) o `N/A`. Usa el modelo real; en
modo demo estas pruebas no evalúan el detector.

### 4.1 Cobertura por denominación

| Clase | Anverso | Reverso | 15 cm | 25 cm | 40 cm | Luz baja | Reflejo | Desgaste/doblez |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| $20 billete | | | | | | | | |
| $50 billete | | | | | | | | |
| $100 billete | | | | | | | | |
| $200 billete | | | | | | | | |
| $500 billete | | | | | | | | |
| $1,000 billete | | | | | | | | |
| $1 moneda | | | | | | | | |
| $2 moneda | | | | | | | | |
| $5 moneda | | | | | | | | |
| $10 moneda | | | | | | | | |
| $20 moneda | | | | | | | | |

Criterio: al menos 8 de 10 intentos correctos por celda en condiciones
normales; 6 de 10 en luz baja o desgaste. Un falso positivo de otra
denominación es más grave que un “no reconocido”.

### 4.2 Condiciones difíciles

| ID | Condición | Procedimiento | Esperado |
| --- | --- | --- | --- |
| D1 | Billete doblado a la mitad | Dobla en vertical y muestra ambas mitades | Detecta o pide enderezar; no anuncia una denominación equivocada |
| D2 | Billete arrugado | Arruga sin romper y alisa parcialmente | Detecta con confianza menor; no confunde $100 con $200 |
| D3 | Esquina doblada | Dobla una esquina ~2 cm | Detecta la pieza completa |
| D4 | Oclusión 20–30 % | Tapa un borde con un dedo | Detecta si la parte visible basta; si no, no inventa |
| D5 | Moneda desgastada | Usa una moneda vieja, opaca o con relieve bajo | Detecta o indica baja confianza; no confunde $1/$2/$5 |
| D6 | Reflejo directo | Inclina bajo una lámpara | No debería bloquear la app; puede pedir cambiar ángulo |
| D7 | Luz baja | Menos de ~46 lux según `frame-analyzer` | Alerta “Hay poca luz” tras ~1.6 s; no anuncia a ciegas |
| D8 | Fondo con otras monedas | Monedas no mexicanas o fichas alrededor | No las cuenta; si duda, no anuncia |
| D9 | Varias piezas | 2–4 piezas separadas | Modo individual anuncia cada una; modo suma suma todas |
| D10 | Dos piezas iguales | Dos billetes de $20 separados | Modo suma cuenta 2; modo individual no repite la misma pista |
| D11 | Movimiento | Mueve la pieza lentamente | La estabilización evita anuncios hasta tener N frames |
| D12 | Manos | Sostén la pieza con la mano | No confunde la mano con dinero |
| D13 | Retrato/vertical | Gira el teléfono | La UI y el video se adaptan; no hay recortes que oculten la pieza |
| D14 | Zoom 200 %/400 % | Aumenta el zoom del navegador | No hay solapamientos críticos; el foco sigue visible |

### 4.3 Modos y anuncios

| ID | Caso | Esperado |
| --- | --- | --- |
| M1 | Modo individual, 3 objetos | Un anuncio por denominación estable, sin repetir la misma pista |
| M2 | Modo individual, misma denominación repetida | No vuelve a anunciar hasta que cambie la escena o pase el cooldown |
| M3 | Modo suma, 3 objetos | “Total en escena: …”, con composición de billetes/monedas |
| M4 | Modo suma, quitar un objeto | Nuevo total tras el debounce; no anuncia el total viejo |
| M5 | Modo suma, escena vacía | “No quedan objetos en escena. La suma está en cero pesos.” una vez |
| M6 | Reiniciar lectura | Limpia resultado, cajas, total y cola; vuelve a anunciar si hay piezas |
| M7 | Repetir | Repite el último anuncio con voz crítica, incluso con voz desactivada |
| M8 | Instrucciones | Botón “Escuchar instrucciones” habla la guía y actualiza el último anuncio |
| M9 | Cambio de modo | Anuncia el modo y reinicia la firma de suma |
| M10 | Cambio de tema/texto | No interrumpe una detección en curso; el foco se mantiene |

### 4.4 Alertas

| ID | Caso | Esperado |
| --- | --- | --- |
| A1 | Poca luz | Alerta crítica una vez, con cooldown; se recupera al iluminar |
| A2 | Baja confianza | Tras ~2.6 s, pide acercar/evitar reflejos |
| A3 | Objeto no reconocido | Tras ~7 s con detalle suficiente, avisa; no lo repite cada frame |
| A4 | Cámara congelada | Alerta tras ~3.4 s y cooldown de 20 s |
| A5 | Cola de voz | Una alerta crítica interrumpe un anuncio normal sin dejar la cola trabada |
| A6 | Muchas alertas | No se apilan; se respetan cooldowns y prioridades |

## 5. Métricas de rendimiento

### 5.1 Calidad del modelo

```powershell
python training\scripts\evaluate_saved_model.py `
  --saved-model training\exported_model\saved_model `
  --root training\dataset --split val --out training\eval
```

Registra:

- mAP@0.5 global y AP por clase.
- Precision, recall y F1 con el umbral de la app (0.55).
- Matriz de confusión de las clases que más se confunden ($20/$50, $100/$200,
  $1/$2, $5/$10/$20).
- Falsos positivos por minuto en una escena sin dinero.
- Falsos negativos por denominación en la matriz 4.1.

Objetivos: ver tabla en [`training/README.md`](training/README.md#evaluación-independiente).
No publiques un modelo con mAP@0.5 < 0.70 sin advertir que es un prototipo.

### 5.2 Latencia y FPS en el dispositivo

La app muestra `FPS` e `Inferencia` en la tarjeta de cámara. Para una medición
más fina:

1. Abre DevTools → Performance, graba 30 segundos con una pieza en escena.
2. Anota los tiempos entre `requestAnimationFrame` y el fin de la inferencia.
3. Repite 3 veces en el dispositivo objetivo, con la app en primer plano.
4. Registra p50 y p95; no solo el promedio.

| Métrica | Cómo se mide | Objetivo |
| --- | --- | --- |
| FPS de inferencia | Estado `FPS` durante 30 s | ≥ 6 en gama media; ≥ 10 en gama alta |
| Latencia p50 | Tiempo de `detector.detect` | ≤ 250 ms |
| Latencia p95 | Percentil 95 de 30 frames | ≤ 500 ms en gama media |
| Tiempo hasta primer anuncio | Cronómetro desde que la pieza entra al marco | ≤ 2.5 s en condiciones normales |
| Tiempo de arranque de cámara | Desde el toque hasta `Activa` | ≤ 3 s |
| Tiempo de carga del modelo | Desde la recarga hasta `Listo` | ≤ 8 s en Wi-Fi |
| Memoria/estabilidad | 10 min continuos | Sin recargar, sin fugas visibles, sin sobrecalentamiento |
| Batería | 10 min con cámara e inferencia | Anotar % de caída y temperatura |

### 5.3 Precisión en campo

Para cada condición de la matriz 4.1, registra:

- intentos totales;
- aciertos;
- confusiones (qué denominación dijo);
- “no reconocido”;
- tiempo hasta el anuncio;
- si la alerta de luz/confianza se disparó.

Fórmulas:

```text
precisión = aciertos / (aciertos + confusiones)
recall = aciertos / (aciertos + no_reconocidos + confusiones)
tasa_de_error = (confusiones + no_reconocidos) / intentos
```

Un “no reconocido” es preferible a una confusión. Si la app confunde $50 con
$100, no es un fallo cosmético: puede cambiar el vuelto.

## 6. Auditoría de accesibilidad

La auditoría automática detecta una parte del problema; el resto requiere teclado,
lector de pantalla y ojos humanos. Registra cada fallo con el ID de la tabla y
adjunta una captura solo si no expone datos personales.

### 6.1 Criterios mínimos

| Criterio | Meta | Cómo se comprueba |
| --- | --- | --- |
| Contraste de texto normal | AA: ≥ 4.5:1; AAA en alto contraste: ≥ 7:1 | DevTools → Inspeccionar → color, o un medidor de contraste |
| Texto grande (≥ 24 px o ≥ 18.66 px en negrita) | AA: ≥ 3:1; AAA: ≥ 4.5:1 | Igual que el anterior, con el texto ampliado |
| Componentes e indicadores de foco | ≥ 3:1 contra el fondo adyacente | Inspección visual y medidor |
| Nombres y roles | Todos los controles tienen nombre accesible y rol correcto | Árbol de accesibilidad de DevTools |
| Regiones vivas | Cada anuncio de voz tiene equivalente textual | Leer `#live-polite` y `#live-assertive` en el inspector |
| Objetivos táctiles | ≥ 48 × 48 px en botones, interruptores y controles | DevTools → caja del elemento |
| Zoom | 200 % y 400 % sin pérdida de contenido ni solapamientos | Navegador de escritorio y zoom del sistema |
| Movimiento | Se desactiva con `prefers-reduced-motion: reduce` | DevTools → Rendering → Emulate CSS media |
| Teclado | Todo se alcanza y se opera sin ratón | Recorrido completo con Tab, Shift+Tab, Enter, Espacio y flechas |

La app busca AA en todos los temas y AAA para el texto principal del tema de
alto contraste. Si una combinación no llega, se corrige el color; no se rebaja
la meta.

### 6.2 Teclado y foco

Haz el recorrido con el ratón desconectado y sin tocar la pantalla.

| ID | Acción | Resultado esperado |
| --- | --- | --- |
| K1 | Pulsa Tab en la primera carga | Aparece «Saltar al contenido principal» con foco visible; Enter lleva al contenido |
| K2 | Recorre toda la página con Tab | Se alcanzan enlace de marca, navegación, botones, modos, ajustes, enlaces del pie y controles de la guía |
| K3 | Recorre en sentido inverso con Shift+Tab | El orden es coherente y no se pierde el foco |
| K4 | Activa botones con Enter y con Espacio | La acción se ejecuta una sola vez, sin desplazamiento accidental |
| K5 | Cambia de modo con Alt+M | El modo cambia, se anuncia y `aria-pressed` refleja el estado |
| K6 | Inicia/detiene con Alt+C | La cámara arranca o se detiene; el foco permanece en un lugar lógico |
| K7 | Repite y reinicia con Alt+R y Alt+S | Se ejecutan las acciones sin robar el foco al lector de pantalla |
| K8 | Activa los interruptores de texto grande, voz y vibración | Cambian con Espacio y anuncian su estado (`role="switch"`) |
| K9 | Ajusta volumen, velocidad, confianza, estabilización y espera | Las flechas, Home y End mueven el valor; el `output` asociado se actualiza |
| K10 | Abre «Opciones avanzadas de detección» | El `summary` se abre con Enter/Espacio y el contenido queda accesible |
| K11 | Provoca un aviso y pulsa Escape | El aviso se cierra y el foco vuelve a un sitio predecible |
| K12 | Mantén Tab durante 30 pasos | No hay trampas de teclado ni elementos inalcanzables |
| K13 | Cambia de tema con el teclado | El foco no se pierde y el cambio no interrumpe una detección en curso |
| K14 | Activa el enlace de ayuda del pie | Llega a `#instrucciones` o al documento correcto |

El foco visible debe ser evidente en los cuatro temas, sobre fondos claros,
oscuros, dorados y de alto contraste. No basta con que el navegador dibuje un
contorno tenue: compruébalo en el tema oscuro y en alto contraste.

### 6.3 Nombres, roles y regiones

Revisa el árbol de accesibilidad (DevTools → Elements → Accessibility) y no solo
el HTML.

| ID | Elemento | Esperado |
| --- | --- | --- |
| N1 | Encabezado y navegación | Landmarks `banner`/`navigation` con nombre; el título principal es el único `h1` |
| N2 | Contenido principal | Landmark `main` y secciones con encabezados jerárquicos |
| N3 | Botones de icono | Nombre accesible, por ejemplo «Cambiar de cámara»; el SVG es decorativo |
| N4 | Botones de cámara repetidos | Todos tienen nombre claro y el estado se refleja en el texto visible |
| N5 | Modos individual/suma | Botones con `aria-pressed`; el estado actual también se anuncia |
| N6 | Selector de tema | Cuatro botones con `aria-pressed`; no se anuncian como enlaces |
| N7 | Interruptores | Rol `switch`, estado marcado/desmarcado y ayuda asociada |
| N8 | Deslizadores | `<label>` asociado y `<output>` con el valor actual |
| N9 | Barra de confianza | `role="progressbar"` con `aria-valuenow` actualizado |
| N10 | Resultado y total | Se leen como texto, no como una imagen; no dependen solo del color |
| N11 | Regiones vivas | `#live-polite` recibe anuncios normales; `#live-assertive` recibe alertas |
| N12 | Alertas | `role="alert"`, título y mensaje; el botón de cerrar tiene nombre |
| N13 | Modo demostración | El banner y la marca de agua se anuncian como simulación, no como detección real |
| N14 | Iconos y adornos | `aria-hidden="true"` o texto alternativo solo cuando aportan información |

Cuidado con los anuncios duplicados: si la voz de la app está activa y el lector
de pantalla también lee la región viva, se escucharán dos voces. Prueba ambos
modos y documenta la recomendación de desactivar una de las dos.

### 6.4 Lector de pantalla

Haz una pasada en iPhone con VoiceOver y otra en Android con TalkBack. Si no
tienes ambos dispositivos, registra cuál quedó sin probar; no lo marques como
aprobado.

| ID | Paso | Esperado |
| --- | --- | --- |
| SR1 | Navega por encabezados y landmarks | Se entiende la estructura sin ver la pantalla |
| SR2 | Lee la tarjeta de cámara | Estado, modelo, FPS y cámara tienen etiquetas comprensibles |
| SR3 | Activa «Iniciar cámara y voz» | Se pide permiso, se anuncia el estado y no se queda en silencio |
| SR4 | Coloca una pieza estable | Se anuncia denominación y confianza una sola vez por pista |
| SR5 | Pulsa Repetir | Se repite el último anuncio aunque la voz de la app esté desactivada |
| SR6 | Cambia a modo suma y retira una pieza | Se anuncia el total nuevo; no se lee el total anterior |
| SR7 | Vacía la escena | Se anuncia una vez que la suma quedó en cero |
| SR8 | Activa una alerta crítica | Interrumpe el anuncio normal y no deja la cola trabada |
| SR9 | Recorre ajustes | Los valores de los deslizadores se leen al cambiarlos y persisten al recargar |
| SR10 | Cierra la app y vuelve a abrirla | Los ajustes se conservan y el foco inicial es razonable |
| SR11 | Activa texto grande y alto contraste | El lector sigue leyendo el mismo contenido, sin elementos duplicados |
| SR12 | Desactiva la voz de la app | Los anuncios siguen llegando por las regiones vivas |

VoiceOver: activa el rotor y recorre «Encabezados», «Formularios» y «Puntos de
referencia». TalkBack: usa «Leer desde arriba» y «Navegación por controles».
Escucha también con el volumen del sistema al 50 % y con auriculares, porque el
volumen de `speechSynthesis` no siempre coincide con el del lector.

### 6.5 Contraste, color y movimiento

| ID | Caso | Esperado |
| --- | --- | --- |
| C1 | Tema claro: texto principal y secundario | Cumple AA; el secundario no queda gris ilegible |
| C2 | Tema oscuro: texto y botones | Cumple AA; los bordes no desaparecen |
| C3 | Alto contraste: texto principal | Objetivo AAA; el foco y los estados se distinguen sin color |
| C4 | Botón primario, outline y peligro | Texto legible en reposo, hover y foco; no se depende solo del color |
| C5 | Badges y tarjetas de resultado | El texto sobre dorado, azul y rojo cumple el umbral correspondiente |
| C6 | Cajas sobre el video | La etiqueta se lee sobre fondos claros y oscuros; no tapa la pieza |
| C7 | `prefers-reduced-motion: reduce` | Se detienen scanline, pulsos y transiciones no esenciales; la voz sigue igual |
| C8 | `forced-colors` de Windows | Los controles siguen visibles y operables; si algo falla, se documenta como limitación |

No confíes solo en la vista: usa un medidor de contraste y anota los valores en
el informe. Un texto dorado sobre blanco suele fallar; compruébalo.

### 6.6 Diseño responsivo y tamaño

| ID | Vista | Esperado |
| --- | --- | --- |
| R1 | 320 × 568 px | Sin desplazamiento horizontal; los controles principales se alcanzan |
| R2 | 360 × 800 px y 390 × 844 px | El marco de cámara y la tarjeta de resultados no se solapan |
| R3 | 768 × 1024 px | La cuadrícula usa el espacio sin dejar columnas vacías |
| R4 | 1280 × 800 px | El contenido no se estira en exceso; la lectura sigue siendo cómoda |
| R5 | Horizontal en teléfono | La cámara y los controles siguen utilizables; no se corta el botón de detener |
| R6 | Zoom 200 % y 400 % | No se oculta información crítica; el foco visible no queda fuera de pantalla |
| R7 | Texto grande activado | No hay recortes, solapamientos ni botones de menos de 44 px |
| R8 | Muesca/barra de gestos | Los controles respetan `safe-area-inset-*` |
| R9 | Orientación bloqueada o rotada | El estado se conserva y no se reinicia la cámara sin motivo |

### 6.7 Resultado de la auditoría

| Área | Herramienta/persona | Hallazgos críticos | Hallazgos graves | Estado |
| --- | --- | --- | --- | --- |
| axe/Lighthouse | | | | |
| Teclado | | | | |
| VoiceOver | | | | |
| TalkBack | | | | |
| Contraste | | | | |
| Responsive/zoom | | | | |

Criterio de salida: cero violaciones críticas o graves sin justificar. Una
violación moderada puede aceptarse si no impide completar la tarea y queda
registrada con fecha de corrección.

## 7. Consentimiento informado para el dataset

Esta plantilla es una guía, no asesoría legal. Adáptala a la legislación de tu
país y a las políticas de tu institución. En México, trata los datos personales
conforme a la LFPDPPP y obtén consentimiento expreso para cualquier dato
personal o imagen identificable.

### 7.1 Datos de la sesión

| Campo | Valor |
| --- | --- |
| Proyecto | Asistente Financiero Visual |
| Responsable | |
| Institución/equipo | |
| Fecha y lugar | |
| Persona participante | |
| Persona que captura | |
| Personas acompañantes | |
| Propósito | Entrenar y evaluar un detector de billetes y monedas mexicanas |
| Instrumento | Teléfono o cámara, sin audio salvo consentimiento aparte |
| Duración estimada | |
| Almacenamiento | Dispositivo local y unidad institucional con acceso limitado |
| Publicación prevista | Sí / No / Solo derivados no identificables |
| Licencia del dataset | |
| Contacto para dudas o retiro | |

### 7.2 Qué se captura y qué se evita

- Se capturan imágenes de billetes y monedas, manos y fondos de escritorio.
- Evita rostros, documentos de identidad, direcciones, números de serie legibles,
  pantallas con datos personales y personas que no hayan consentido.
- No se graba audio ni se toman datos biométricos de forma intencional.
- Si aparece una persona o un dato personal por accidente, se borra o se difumina
  antes de incorporar la imagen al dataset.
- No se pide manipular efectivo de alto valor ni trasladarlo a un lugar público.

### 7.3 Texto para leer y firmar

> Yo, ________________________________________, acepto participar en la captura
> de imágenes para el proyecto **Asistente Financiero Visual**.
>
> **Propósito.** Entender y explicar cómo se capturan y etiquetan billetes y
> monedas mexicanas para entrenar un modelo de visión artificial. El modelo se
> usará como apoyo académico para personas ciegas o con baja visión; no
> certificará la autenticidad del dinero.
>
> **Procedimiento.** Se tomarán fotos o video de billetes y monedas sobre una
> superficie, con distintas luces, distancias, ángulos y estados de conservación.
> La sesión dura aproximadamente ______ minutos y puedo detenerme en cualquier
> momento sin dar explicaciones.
>
> **Datos.** Se recopilan imágenes, fecha, dispositivo y etiquetas de las piezas.
> No se recopilan rostros, voz, documentos oficiales ni datos financieros. Las
> imágenes se guardan en ______________________ con acceso limitado a
> ______________________.
>
> **Riesgos y beneficios.** El riesgo principal es la exposición accidental de
> información en el fondo o de personas presentes; se mitigará revisando y
> difuminando las imágenes. No recibo pago. El beneficio es contribuir a una
> herramienta de accesibilidad y a la documentación abierta del proyecto.
>
> **Publicación y licencia.** Entiendo que las imágenes o sus derivados podrían
> publicarse con la licencia ______________________. Puedo solicitar que se
> excluyan mis imágenes o que se eliminen antes de la publicación escribiendo a
> ______________________.
>
> **Derechos.** Puedo solicitar acceso, corrección, eliminación u oposición al
> tratamiento de mis datos, y retirar este consentimiento sin consecuencias.
> Conservaré una copia de este documento.
>
> **Declaración.** He leído o me han leído esta información, entendí el propósito
> y acepto participar de forma voluntaria.

| Marque | Declaración |
| --- | --- |
| ☐ | Entiendo el propósito y el procedimiento. |
| ☐ | Acepto que se capturen imágenes de mis manos y del entorno controlado. |
| ☐ | Acepto la publicación/licencia indicada, o solicito exclusión. |
| ☐ | Sé cómo retirar mi consentimiento y a quién contactar. |

Firmas:

| Rol | Nombre | Firma | Fecha |
| --- | --- | --- | --- |
| Persona participante | | | |
| Representante legal (si es menor) | | | |
| Responsable del proyecto | | | |
| Testigo (opcional) | | | |

Para menores de edad o personas sin capacidad legal para consentir, firma la
persona responsable y explica el procedimiento en lenguaje sencillo. Nunca
condiciones la participación a la firma de este documento.

## 8. Reporte de errores

Copia esta ficha en el sistema de incidencias del proyecto. No adjuntes fotos de
dinero real, rostros, documentos ni datos de ubicación sin necesidad.

```text
ID:
Fecha y hora:
Versión de la app (APP.version / CACHE_VERSION):
Modelo (sha256 o "sin modelo"):
Dispositivo y sistema operativo:
Navegador y versión:
Modo (individual / suma / demo):
Condición de luz y distancia:
Pasos para reproducir:
  1.
  2.
  3.
Resultado esperado:
Resultado observado:
Frecuencia (siempre / intermitente / una vez):
Impacto para una persona ciega o con baja visión:
¿Se puede detener la cámara?:
¿Se anunció una denominación incorrecta?:
Consola/red (texto, sin datos personales):
Captura o video (opcional y revisado):
¿Funciona sin conexión?:
```

Clasificación sugerida:

| Severidad | Criterio | Ejemplos |
| --- | --- | --- |
| S1 crítica | Riesgo de daño, privacidad o pérdida de control | Anuncia una denominación equivocada de forma repetible, sube imágenes, no se puede detener la cámara, la app se cuelga |
| S2 alta | Impide completar la tarea | No anuncia nada con el modelo cargado, un control no se puede usar con teclado o lector, alerta que no se puede cerrar |
| S3 media | Degrada la experiencia | Latencia alta, texto cortado en un tamaño de pantalla, mensaje confuso, FPS bajo |
| S4 baja | Cosmética | Icono desalineado, texto redundante, animación que no aporta |

Un falso positivo de denominación se trata como S1 hasta demostrar que no se
repite en condiciones normales. Un fallo de accesibilidad que bloquee el uso se
trata como S2 como mínimo.

## 9. Criterios de liberación y firma

No publiques una versión si falla un criterio bloqueante. Si el proyecto es un
prototipo académico, el README y la interfaz deben decirlo con claridad.

| Área | Criterio bloqueante | Evidencia | Estado |
| --- | --- | --- | --- |
| Automatización | `node --check`, `check-references.cjs`, JSON y notebook sin errores | Salida de consola | |
| Demo | Las seis escenas, la suma, los modos, repetir y reiniciar funcionan sin errores | Prueba manual/CDP | |
| PWA | Instala, abre sin conexión y actualiza sin dejar cachés viejas | DevTools → Application | |
| Modelo | Cumple el contrato y alcanza el mínimo de prototipo o se etiqueta como experimental | `metrics.json` | |
| Detección | 8/10 aciertos en condiciones normales y 6/10 en difíciles; confusiones revisadas | Matriz 4.1 | |
| Accesibilidad | Sin violaciones críticas/graves; teclado y un lector probados | Tablas 6.2–6.7 | |
| Rendimiento | p95 ≤ 500 ms y ≥ 6 FPS en el dispositivo objetivo, o limitación documentada | Medición 5.2 | |
| Privacidad | Ninguna imagen sale del dispositivo; no se guardan fotos ni audio | Red/DevTools y revisión | |
| Documentación | README, TESTING, modelo y entrenamiento actualizados | Revisión | |
| Seguridad | Avisos claros; no se usa la app para certificar autenticidad | Revisión de textos | |

Firma de liberación:

| Rol | Nombre | Fecha | Decisión | Firma |
| --- | --- | --- | --- | --- |
| Desarrollo | | | Publicar / No publicar | |
| QA y pruebas de campo | | | Publicar / No publicar | |
| Accesibilidad | | | Publicar / No publicar | |
| Privacidad y ética | | | Publicar / No publicar | |

En un proyecto individual se pueden cubrir varios roles, pero deben quedar
registrados los tres puntos de vista: funcionamiento, accesibilidad y privacidad.

## 10. Limitaciones conocidas

- **No incluye un modelo entrenado.** Sin `model/model.json`, la app solo puede
  probarse en modo demostración; la cámara real necesita un modelo validado.
- **No verifica autenticidad.** Reconoce una denominación probable, no si un
  billete es falso, está alterado o sigue siendo válido.
- **Confusiones costosas.** $20/$50, $100/$200, $1/$2 y $5/$10/$20 comparten
  rasgos visuales. Un error puede cambiar el vuelto; por eso la app pide
  confirmación y no debe usarse como única fuente.
- **Condiciones difíciles.** Billetes doblados, arrugados, mojados, muy
  desgastados, con reflejos, en sombra o parcialmente ocultos pueden no
  detectarse. La app debería callar antes que inventar una denominación.
- **Piezas superpuestas.** El seguimiento y la suma suponen piezas separadas;
  varios billetes apilados pueden contarse como uno o producir cajas inestables.
- **Monedas pequeñas y de bajo relieve.** La cámara, la distancia y la resolución
  afectan más a las monedas que a los billetes.
- **Sesgo del dataset.** Un modelo entrenado solo con ciertos fondos, manos,
  luces o versiones de billetes puede fallar con otros. Documenta la diversidad
  y la fecha de captura.
- **Voces del sistema.** `speechSynthesis` depende de las voces instaladas; en
  algunos equipos no hay voz es-MX o suena con otra pronunciación. La app elige
  una voz española como respaldo, pero no controla la calidad del dispositivo.
- **Audio y lector de pantalla.** Pueden solaparse. La opción recomendada es
  desactivar la voz de la app si se usa TalkBack o VoiceOver.
- **PWA en iOS.** La instalación, el almacenamiento y la actualización dependen
  de Safari; el sistema puede desalojar la caché. La app debe poder recuperarse
  con red.
- **Rendimiento variable.** WebGL, el modelo y el dispositivo cambian los FPS.
  En equipos sin WebGL la inferencia puede ser demasiado lenta; la app debe
  informar y no bloquear la interfaz.
- **Pruebas de accesibilidad finitas.** Una auditoría no demuestra que la app sea
  usable por todas las personas. Incorpora pruebas con usuarios ciegos o con baja
  visión antes de presentarla como solución de accesibilidad.
- **Sin backend ni analítica.** No hay telemetría; los fallos deben reportarse
  manualmente. Tampoco hay sincronización entre dispositivos.
- **Contexto financiero.** No sustituye a un cajero, banco, docente o persona de
  confianza. No uses la app para aceptar pagos sin otra verificación.

## 11. Lista final de verificación

Marca la casilla solo cuando tengas evidencia. Una casilla vacía no es un
“pasa”.

### Automatización y archivos

- [ ] `node --version` es 18 o superior.
- [ ] Todos los módulos, `escripts.js`, el service worker y los scripts de
      `tools/` pasan `node --check`.
- [ ] `node tools/check-references.cjs` termina con código 0.
- [ ] `manifest.json` y `model/model-config.json` son JSON válido.
- [ ] `node tools/check-notebook.cjs` compila las celdas del notebook.
- [ ] Los scripts de `training/scripts/` pasan `py_compile` sin errores.
- [ ] No hay TODO, función vacía ni marcador de relleno en el código de la app.

### App y modelo

- [ ] La demo funciona con las seis escenas y anuncia el total correcto.
- [ ] Iniciar, detener, cambiar cámara, repetir y reiniciar funcionan.
- [ ] Modo individual y modo suma se comportan como en las tablas 4.3 y 4.4.
- [ ] El modelo real carga y muestra `Modelo listo`, o el modo demostración se
      explica con claridad.
- [ ] Se probaron modelo ausente, corrupto e incompatible (E5–E7).
- [ ] Se probaron permisos, cámara ocupada, sin cámara y cámara desconectada
      (E1–E4, E8).
- [ ] Las alertas de luz, confianza, objeto no reconocido y cámara congelada
      respetan sus cooldowns.
- [ ] El umbral, la estabilización y la espera entre anuncios cambian el
      comportamiento y persisten al recargar.

### PWA y privacidad

- [ ] Manifest, iconos 192/512/maskable y atajos son válidos.
- [ ] El service worker se activa y la app abre sin conexión tras la primera
      carga.
- [ ] El modelo cacheado sigue disponible sin conexión.
- [ ] El banner de actualización aparece al cambiar `CACHE_VERSION` y las cachés
      viejas se eliminan.
- [ ] La app se instala en Android y se agrega a inicio en iOS.
- [ ] No hay solicitudes de imágenes de cámara a ningún servidor.
- [ ] No se guardan fotos, video ni audio; solo ajustes en `localStorage`.
- [ ] Los textos de privacidad y seguridad son visibles y correctos.

### Accesibilidad

- [ ] axe/Lighthouse no reporta violaciones críticas o graves.
- [ ] El recorrido completo con teclado pasa K1–K14.
- [ ] VoiceOver o TalkBack completa SR1–SR12; si falta un dispositivo, queda
      registrado.
- [ ] Contraste AA en los cuatro temas y AAA en el texto principal del tema de
      alto contraste.
- [ ] Los controles principales miden al menos 48 × 48 px.
- [ ] Zoom 200 %/400 %, texto grande y orientación no rompen la interfaz.
- [ ] `prefers-reduced-motion` detiene las animaciones no esenciales.
- [ ] Las regiones vivas no duplican anuncios de forma descontrolada.
- [ ] Los estados de cámara, modelo, modo y suma se pueden entender sin mirar.

### Campo y rendimiento

- [ ] Matriz 4.1 completa para las 11 denominaciones, anverso y reverso.
- [ ] Condiciones D1–D14 probadas y documentadas.
- [ ] p50, p95, FPS y tiempo hasta el primer anuncio medidos en el dispositivo
      objetivo.
- [ ] Prueba de 10 minutos sin fugas, cierres ni sobrecalentamiento.
- [ ] Se registraron falsos positivos por minuto en una escena sin dinero.
- [ ] Las confusiones peligrosas tienen incidencia abierta y decisión de
      liberación.

### Cierre

- [ ] README, TESTING, modelo y entrenamiento describen la versión publicada.
- [ ] `CACHE_VERSION` se incrementó después del último cambio de assets.
- [ ] El modelo tiene hash, fecha, dataset y métricas registradas.
- [ ] La plantilla de consentimiento se usó para cada persona del dataset.
- [ ] Se firmó la liberación o se documentó por qué no se publica.
- [ ] Se comunicaron las limitaciones a las personas usuarias y al equipo.

## 12. Registro final

| Campo | Resultado |
| --- | --- |
| Versión y fecha | |
| Modelo y hash | |
| Dispositivo y navegador | |
| Automatización | Pasa / Falla |
| Demo y cámara | Pasa / Falla |
| PWA/offline | Pasa / Falla |
| Accesibilidad | Pasa / Falla / Con observaciones |
| Campo y rendimiento | Pasa / Falla / Con observaciones |
| Incidencias abiertas | |
| Decisión | Publicar / No publicar / Prototipo etiquetado |
| Responsable y fecha | |

