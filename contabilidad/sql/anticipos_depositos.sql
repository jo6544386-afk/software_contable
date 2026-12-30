-- Ejecutar una sola vez en MySQL para habilitar los avisos de depósito / anticipos
-- y sus comprobantes adjuntos (los modelos usan managed=False).

CREATE TABLE IF NOT EXISTS anticipos_depositos (
    id INT NOT NULL AUTO_INCREMENT,
    usuario_id INT NOT NULL,
    registrado_por_id INT NOT NULL,
    periodo_id INT NOT NULL,
    fecha_deposito DATE NOT NULL,
    monto DECIMAL(15,2) NOT NULL,
    referencia VARCHAR(150) DEFAULT NULL,
    observacion TEXT DEFAULT NULL,
    nombre_archivo VARCHAR(255) NOT NULL,
    extension VARCHAR(10) NOT NULL,
    ruta_archivo VARCHAR(500) NOT NULL,
    tamano_bytes BIGINT NOT NULL,
    estado ENUM('ACTIVO','ANULADO') COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'ACTIVO',
    fecha_creacion DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    anulado_por_id INT DEFAULT NULL,
    fecha_anulacion DATETIME DEFAULT NULL,
    motivo_anulacion TEXT DEFAULT NULL,
    PRIMARY KEY (id),
    KEY idx_anticipos_usuario_fecha (usuario_id, fecha_deposito),
    KEY idx_anticipos_estado (estado),
    KEY fk_anticipo_registrado_por (registrado_por_id),
    KEY fk_anticipo_periodo (periodo_id),
    KEY fk_anticipo_anulado_por (anulado_por_id),
    CONSTRAINT fk_anticipo_usuario FOREIGN KEY (usuario_id) REFERENCES usuarios (id),
    CONSTRAINT fk_anticipo_registrado_por FOREIGN KEY (registrado_por_id) REFERENCES usuarios (id),
    CONSTRAINT fk_anticipo_periodo FOREIGN KEY (periodo_id) REFERENCES periodos_contables (id),
    CONSTRAINT fk_anticipo_anulado_por FOREIGN KEY (anulado_por_id) REFERENCES usuarios (id),
    CONSTRAINT chk_anticipo_monto_positivo CHECK (monto > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE notificaciones
    MODIFY COLUMN tipo ENUM('CAMBIO_ESTADO','VENCIMIENTO','EXCEPCION','ANTICIPO')
    COLLATE utf8mb4_unicode_ci NOT NULL;
