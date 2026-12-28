-- Habilita crear legalizaciones sin clasificación para que Contabilidad
-- asigne la cuenta de gasto y el centro de costo durante la revisión.
ALTER TABLE consumos
    MODIFY COLUMN concepto_id INT NULL,
    MODIFY COLUMN centro_costo_id INT NULL;
