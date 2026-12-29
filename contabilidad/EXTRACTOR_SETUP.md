# Extractor de documentos de legalizacion

El endpoint acepta PDF, JPG/JPEG, PNG, WEBP, XLSX, XLS y CSV, con un limite de 10 MB. El contenido se procesa en memoria y el extractor no crea archivos temporales.

## Dependencias Python

Desde la raiz del proyecto, instala las dependencias del extractor en el entorno virtual activo:

```powershell
pip install -r requirements-extractor.txt
```

El archivo incluye `pymupdf`, `pytesseract`, `Pillow`, `openpyxl`, `pandas` y `xlrd` (necesario para `.xls`).

## Tesseract OCR en Windows/XAMPP

1. Instala Tesseract OCR para Windows e incluye el idioma espanol (`spa.traineddata`).
2. Define `TESSERACT_CMD` con la ruta completa al ejecutable, por ejemplo `C:\Program Files\Tesseract-OCR\tesseract.exe`.
3. Si `spa.traineddata` no esta en la carpeta estandar `tessdata`, define `TESSDATA_PREFIX` con la ubicacion correcta.
4. Si Django corre como servicio Apache desde XAMPP, configura las variables en el entorno del servicio y reinicia Apache/XAMPP. Las variables definidas en otra consola no se heredan por un servicio ya iniciado.
5. Verifica que la cuenta que ejecuta Apache pueda ejecutar Tesseract y leer los datos del idioma espanol.

Los PDF usan primero el texto de PyMuPDF y pasan a OCR cuando el texto extraido es insuficiente. Los PDF escaneados y las imagenes usan Tesseract con `lang='spa'`. Los datos extraidos deben revisarse antes de guardar.
