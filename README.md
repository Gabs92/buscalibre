# Seguimiento de precios Buscalibre

Revisa cada día los precios de los libros de la lista pública
<https://www.buscalibre.cl/v2/libros_81329_l.html>, guarda el historial en
`data/history.csv` y **envía un correo solo cuando un libro llega a un precio
más bajo que cualquier precio registrado antes** (una baja real, no una
"oferta" sobre un precio base inflado).

`REPORT.md` se actualiza en cada ejecución con el precio de hoy, el mínimo, el máximo
y la mediana de cada libro. Marca con ⚠️ las "ofertas" que muestran un precio tachado
cuando el precio actual no es menor que el mínimo ya registrado.

## Configuración (una sola vez)

1. **Contraseña de aplicación de Gmail**: activa la verificación en 2 pasos en tu cuenta
   de Google y crea una contraseña en <https://myaccount.google.com/apppasswords>.
2. En GitHub: **Settings → Secrets and variables → Actions → New repository secret**, crea:
   - `SMTP_USER`: tu dirección de Gmail (desde donde sale el correo)
   - `SMTP_PASSWORD`: la contraseña de aplicación del paso 1
   - `EMAIL_TO`: la dirección donde quieres recibir los avisos
3. En **Actions → Seguimiento de precios → Run workflow**, ejecútalo una vez a mano para
   comprobar que lee los libros. Desde ahí corre solo todos los días.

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
python -m pytest tests     # pruebas
```
