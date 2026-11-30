# Factura rechazada por ARCA (sin CAE)
Si una factura queda en estado "Rechazada" y no obtiene CAE, el detalle del rechazo aparece en Comprobantes > Emitidos > Ver detalle.
Los rechazos más comunes son: punto de venta no habilitado, CUIT del receptor inválido y fecha fuera del rango permitido (hasta 5 días antes o después de la fecha actual para servicios).
Si el rechazo indica "servicio no disponible" o un error de comunicación con ARCA, es un problema de nuestra integración: si afecta a varios clientes es prioridad alta y se escala con un issue.
