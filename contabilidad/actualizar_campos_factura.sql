-- Ejecutar una sola vez en la base de datos existente antes de desplegar el codigo.
ALTER TABLE consumos
    ADD COLUMN descripcion VARCHAR(500) NULL,
    ADD COLUMN forma_pago VARCHAR(30) NULL;
