# GARANTÍAS DE PURGA Y REDACCIÓN REAL

## 1. Diferencia frente a Ocultación Visual
Una caja negra superpuesta mediante CSS, canvas, anotaciones visuales o resaltados en procesadores de texto **NO ES REDACCIÓN SEGURA**. El texto permanece subyacente y es trivialmente recuperable mediante copy-paste o inspección del código binario.

## 2. Garantía Técnica en PDF
1. PyMuPDF localiza los rectángulos exactos en las corrientes del PDF. Cada valor aprobado se busca en **todas las páginas**, con el mismo criterio que el verificador (sin distinguir acentos, mayúsculas ni espaciado, y a través de saltos de línea), no solo en la página donde se detectó.
2. Se inyecta una anotación de redacción física (`add_redact_annot`).
3. Se invoca `apply_redactions()`, que físicamente sobrescribe y elimina los caracteres y comandos de dibujado de la página.
4. Se sanea la cabecera Info y metadatos XML (Author, Subject, Producer, ModDate).
5. Se guarda con `garbage=4`, `deflate=True`, `clean=True`.

## 3. Garantía Técnica en DOCX (OOXML)
1. Se redacta el **texto visible** de cada parte XML del contenedor ZIP (cuerpo, tablas anidadas, cuadros de texto, cabeceras y pies de cualquier tipo, notas al pie, comentarios, texto eliminado en control de cambios y DrawingML), con el mismo criterio normalizado que el verificador y **a través de los límites entre *runs*** (Word parte una frase en varios runs al cambiar el formato). El formato, las imágenes y los enlaces del resto del párrafo se conservan.
2. Una pasada literal posterior sanea valores fuera de nodos de texto (atributos, destinos de hipervínculos en `.rels`, propiedades del documento).
3. Sustitución por marca segura `[REDIGIDO]`.
4. Los XML de la carga se analizan con un parser que no expande entidades ni accede a la red.

## 4. Política Fail-Closed
El motor reabre el archivo generado y extrae su texto completo. Si alguna cadena aprobada sigue existiendo en el texto extraíble o metadatos, el proceso **ABORTA** y la descarga segura queda bloqueada. En DOCX la verificación se hace tanto sobre el XML crudo como sobre el texto visible de cada parte, de modo que un valor partido en varios runs no escapa a la comprobación.

## 5. Alcance de la verificación
El verificador solo puede comprobar los valores **aprobados**: no detecta datos personales que el detector no haya propuesto. La calidad de la detección (NER local y reglas) determina qué se ofrece a revisión; la revisión humana previa a la purga es obligatoria.
