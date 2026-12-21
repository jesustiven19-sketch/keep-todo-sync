# Google Home → Microsoft To Do (gratis, con GitHub)

Le dices al Google Home *"añade aceite a la lista de la compra"*. Google lo apunta en Keep, en "Mi lista de la compra". Cada 5 minutos el programa (en GitHub Actions) revisa Keep, que pasa los productos nuevos a tu lista de Microsoft To Do y los borra de Keep. Tú solo usas To Do.

## Coste: 0 €, sin tarjeta

- **GitHub Actions** (lo que ejecuta el programa) es **ilimitado y gratis en repositorios públicos**, por eso el repositorio es público: así puede revisar cada 5 minutos.
- Público solo significa que se ve el código. Las claves están en *secrets* (nunca visibles), el estado va cifrado y los registros no muestran tus productos ni tus listas. Tu correo también está guardado como secret.
- Tu cuenta **no tiene ningún método de pago**, así que GitHub no puede cobrarte nada.
- Una vez al día el propio programa se "reactiva", porque GitHub pausa los horarios de los repositorios públicos tras 60 días sin actividad.
- **Codespaces** (la terminal en el navegador que usas una vez para configurarlo) incluye 120 horas gratis al mes. Necesitas unos 20 minutos.
- **Microsoft**: se usa la app oficial de Microsoft para conexiones (Microsoft Graph Command Line Tools), así que no hay que registrar nada ni crear ninguna cuenta de Azure.

## Cómo funciona por dentro

1. Entra en Keep y busca tu lista de la compra.
2. Si hay productos nuevos, los limpia un poco (`Un aceite` → `Aceite`) y mira qué tienes ya pendiente en To Do. Así no repite nada (`Plátanos` y `platanos` cuentan como el mismo).
3. Primero crea la tarea en To Do y **solo después** borra el producto de Keep. Si algo falla, el producto se queda en Keep y se reintenta en la siguiente pasada.
4. Las sesiones de Google y Microsoft se guardan **cifradas**: en los *secrets* del repositorio y en la caché de GitHub Actions.
5. Si Google cierra la sesión de Keep, te aparece en To Do la tarea **"⚠️ Reconectar Google Keep"**. Si falla Microsoft, GitHub te manda un correo.

---

## Configuración (una sola vez, unos 20 minutos)

### 1. Abrir un Codespace
En la página del repositorio `keep-todo-sync`, pulsa **Code** (botón verde) → pestaña **Codespaces** → **Create codespace on main**. Se abre un editor con una terminal abajo.

### 2. Subir el programa
Arrastra el archivo `keep-todo-sync.zip` a la columna de archivos de la izquierda del Codespace. Después, en la terminal, escribe:

```bash
unzip -o keep-todo-sync.zip && cp -r keep-todo-sync/. . && rm -rf keep-todo-sync keep-todo-sync.zip
bash setup.sh
```

### 3. Seguir lo que te pide `setup.sh`
- **GitHub:** te da un código y una web. Entras, pones el código y autorizas. Esto sirve para guardar las claves como *secrets* privados.
- **Tus datos:** tu correo de Google y el nombre de tu lista de To Do.
- **Google Keep:** abre `https://accounts.google.com/EmbeddedSetup` en una **ventana de incógnito**, inicia sesión y pulsa "Acepto". La página se queda cargando, y es normal. Pulsa **F12 → Application → Cookies → accounts.google.com** y copia el valor de `oauth_token`. Pégalo en la terminal: no se verá al pegarlo.
- **Microsoft:** te da una web y un código. Entras con tu cuenta de To Do y aceptas.
- **Prueba en seco:** te enseña qué productos pasaría, sin tocar nada.
- Al final guarda las claves, sube el programa y lanza la primera pasada.

### 4. Borrar el Codespace
En https://github.com/codespaces, menú ⋯ → **Delete**. Así no gasta espacio.

---

## Mantenimiento

- **Ver qué ha hecho:** en el repositorio, pestaña **Actions**.
- **Lanzarlo a mano:** Actions → "Compra Keep → To Do" → **Run workflow**.
- **Si aparece en To Do "⚠️ Reconectar Google Keep"** (Google cerró la sesión), desde un ordenador:
  1. En Chrome, ventana de incógnito → `https://accounts.google.com/EmbeddedSetup` → inicia sesión → **Acepto** → **F12 → Application → Cookies → accounts.google.com** → copia el valor de `oauth_token`.
  2. Enseguida (caduca en minutos): en GitHub → **Actions → Compra Keep → To Do → Run workflow**, pega el token en la casilla **oauth_token** y pulsa **Run workflow**.
  3. Cuando termine el primer paso en verde, marca como hecho el aviso en To Do.
- **Si GitHub te avisa por correo de que falló:** casi siempre es la sesión de Microsoft. Abre un Codespace y ejecuta `bash setup.sh` otra vez.
- **Pausarlo:** Actions → el workflow → ⋯ → **Disable workflow**.

## El punto débil, con sinceridad

Leer Keep va por una vía **no oficial** (`gkeepapi`), porque Google no ofrece una para cuentas personales. Puede que algún día Google cierre esa sesión. Para eso están el aviso en To Do y el script de reconexión. Lo de Microsoft es 100 % oficial (Microsoft Graph). GitHub puede retrasar unos minutos las ejecuciones programadas cuando está muy cargado, así que en la práctica es "cada 5-10 minutos".
