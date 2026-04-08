"""
Módulo de consultas SQL para Mesa de Servicio.
"""

query_segmentacion = """
SELECT
    ceco,
    UEN,
    Marca_Proceso,
    Gerencia,
    Segmentacion,
    Pos
FROM [dw_gh_stage].[dbo].[gh_dim_SegmentacionGCO]
WHERE Segmentacion IS NOT NULL
ORDER BY
    CASE WHEN ceco IS NOT NULL THEN 0 ELSE 1 END,
    CASE WHEN UEN = '*' OR UEN IS NULL THEN 1 ELSE 0 END,
    CASE 
        WHEN Marca_Proceso = '*' OR Marca_Proceso IS NULL THEN 1 
        ELSE 0 
    END,
    CASE WHEN Gerencia = '*' OR Gerencia IS NULL THEN 1 ELSE 0 END
"""

query_verificar_ticket = """
SELECT COUNT(*) 
FROM dbo.hec_PA_MesadeServicio 
WHERE No_Servicio = ?
"""

query_merge_tickets = """
MERGE dbo.hec_PA_MesadeServicio AS T
USING (SELECT ? AS No_Servicio) AS S
ON T.No_Servicio = S.No_Servicio

WHEN MATCHED THEN
UPDATE SET
    UEN = ?,
    [Marca o Proceso] = ?,
    Grupo = ?,
    Fecha_abierto = ?,
    Fecha_resuelto = ?,
    Fecha_cerrado = ?,
    Categoría = ?,
    [Usuario solicitante] = ?,
    [Usuario afectado] = ?,
    Estado = ?,
    [description] = ?,
    Cumplimiento = ?,
    DiasxSolucion = ?,
    ANS = ?,
    [Tipo ticket] = ?,
    [Tipo_usuario] = ?,
    [Organización usuario solicitante] = ?

WHEN NOT MATCHED THEN
INSERT (
    No_Servicio,
    UEN,
    [Marca o Proceso],
    Grupo,
    Fecha_abierto,
    Fecha_resuelto,
    Fecha_cerrado,
    Categoría,
    [Usuario solicitante],
    [Usuario afectado],
    Estado,
    [description],
    Cumplimiento,
    DiasxSolucion,
    ANS,
    [Tipo ticket],
    [Tipo_usuario],
    [Organización usuario solicitante]
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
"""
