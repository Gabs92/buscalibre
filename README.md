# Seguimiento de precios Buscalibre

Revisa cada día los precios de los libros de la lista pública
<https://www.buscalibre.cl/v2/libros_81329_l.html>, guarda el historial en
`data/history.csv` y **envía un correo solo cuando un libro llega a un precio
más bajo que cualquier precio registrado antes** (una baja real, no una
"oferta" sobre un precio base inflado).

`REPORT.md` se actualiza en cada ejecución con el precio de hoy, el mínimo, el máximo
y la mediana de cada libro. Marca con ⚠️ las "ofertas" que muestran un precio tachado
cuando el precio actual no es menor que el mínimo ya registrado.

## Estado

✅ Configurado y funcionando desde el 2026-12-16: secretos de correo cargados,
primera revisión hecha (29 libros) y correo de prueba recibido. Corre solo todos los días
a las ~09:17 hora de Chile. Los avisos de bajas reales empiezan cuando cada libro tiene
7 días de historial.

## Cómo funciona

- **Baja real** = el precio de hoy es menor que *todos* los precios registrados antes de ese
  libro. Solo entonces se envía correo, y no se repite si al día siguiente sigue igual.
- Un libro que agregues a la lista empieza su propio historial desde cero.
- Un libro agotado o sin precio aparece en el reporte como "sin precio / agotado" y no
  se registra ese día.

## Uso del día a día

- **Ver precios**: abrir `REPORT.md`.
- **Probar el correo**: *Actions → Seguimiento de precios → Run workflow*, marcar
  "Solo enviar un correo de prueba". Envía un aviso de ejemplo marcado `[PRUEBA]`
  y no toca el historial.
- **Forzar una revisión**: el mismo botón, sin marcar la casilla.
- **Si GitHub pausa la tarea**: GitHub pausa las tareas programadas de repos públicos tras
  60 días sin actividad. Si `REPORT.md` deja de actualizarse, entra a *Actions* y
  reactívala con *Enable workflow*.

## Configuración inicial (ya hecha; solo para rehacerla)

1. **Contraseña de aplicación de Gmail**: activa la verificación en 2 pasos en tu cuenta
   de Google y crea una contraseña en <https://myaccount.google.com/apppasswords>.
2. En GitHub: **Settings → Secrets and variables → Actions → New repository secret**, crea:
   - `SMTP_USER`: tu dirección de Gmail (desde donde sale el correo)
   - `SMTP_PASSWORD`: la contraseña de aplicación del paso 1
   - `EMAIL_TO`: la dirección donde quieres recibir los avisos
3. En **Actions → Seguimiento de precios → Run workflow**, ejecútalo una vez a mano para
   comprobar que lee los libros, y otra con la casilla de correo de prueba marcada.
4. Si cambias la contraseña de Google, la contraseña de aplicación puede dejar de
   funcionar: crea una nueva y actualiza `SMTP_PASSWORD`.

Variables opcionales (pestaña *Variables*, mismo menú):

| Variable | Por defecto | Qué hace |
|---|---|---|
| `LIST_URL` | la lista 81329 | Otra lista pública de Buscalibre |
| `MIN_HISTORY_DAYS` | `7` | Días de historial necesarios antes de empezar a avisar |
| `MIN_DROP_PCT` | `0` | Baja mínima (%) bajo el mínimo histórico para avisar |

Si Buscalibre cambia su página o bloquea el acceso, la ejecución falla y GitHub te avisa
por correo de la ejecución fallida.

## Uso local

```bash
pip install -r requirements.txt
python tracker.py          # sin las variables SMTP_* solo imprime el aviso
TEST_EMAIL=1 python tracker.py   # correo de prueba (requiere SMTP_*)
python -m pytest tests     # pruebas
```
