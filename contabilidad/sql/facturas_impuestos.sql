-- Ejecutar una sola vez en MySQL antes de habilitar el detalle dinámico.
-- La aplicación usa modelos legacy con managed=False, por eso el esquema se crea aquí.
CREATE TABLE IF NOT EXISTS facturas_impuestos (
    id BIGINT NOT NULL AUTO_INCREMENT,
    consumo_id INT NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    base DECIMAL(15,2) NOT NULL,
    tarifa DECIMAL(7,4) NOT NULL,
    signo SMALLINT NOT NULL,
    valor DECIMAL(15,2) NOT NULL,
    PRIMARY KEY (id),
    KEY idx_facturas_impuestos_consumo (consumo_id),
    CONSTRAINT fk_facturas_impuestos_consumo
      FOREIGN KEY (consumo_id) REFERENCES consumos (id) ON DELETE CASCADE,
    CONSTRAINT chk_facturas_impuestos_signo CHECK (signo IN (-1, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
