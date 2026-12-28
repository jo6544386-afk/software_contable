-- Ejecutar una sola vez para guardar los datos laborales capturados al crear usuarios.
-- Los modelos de esta aplicación usan managed=False y no alteran el esquema automáticamente.
ALTER TABLE usuarios
    ADD COLUMN cargo VARCHAR(120) NULL,
    ADD COLUMN area VARCHAR(120) NULL,
    ADD COLUMN punto_atencion VARCHAR(120) NULL;
