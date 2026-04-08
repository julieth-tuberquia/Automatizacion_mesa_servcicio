"""
Script sencillo para actualizar la tabla de Mesa de Servicio.
"""
import sys
import time
import requests 
import pyodbc
import pandas as pd
from datetime import datetime
import re
import json
from pathlib import Path

# Importar y configurar loggers
from loggers import setup_logging
from sql_query import query_merge_tickets, query_segmentacion

execution_logger, error_logger = setup_logging()

# FUNCIONES DE CONFIGURACIÓN
def cargar_configuracion(archivo='config.json'):
    """Carga la configuración desde un archivo JSON"""
    ruta_config = Path(archivo)
    
    if not ruta_config.exists():
        raise FileNotFoundError(f"No se encontró el archivo de configuración: {archivo}")
    
    with open(ruta_config, 'r', encoding='utf-8') as f:
        config = json.load(f)
    
    return config

def obtener_cadena_conexion(config):
    """Construye la cadena de conexión a partir de la configuración"""
    db = config['database']
    return (
        f"DRIVER={{{db['driver']}}};"
        f"SERVER={db['server']};"
        f"DATABASE={db['database']};"
        f"UID={db['user']};"
        f"PWD={db['password']};"
        f"Encrypt=yes;"
        f"TrustServerCertificate=yes;"
    )

def obtener_headers_api(config):
    """Construye los headers para las peticiones a la API"""
    return {
        "Content-Type": "application/json",
        "Authorization": f"rest_api_key={config['api']['key']}"
    }

#  FUNCIÓN ÚNICA CON FILTRO 
def construir_endpoint(endpoint_base, campos, equipos=None):
    """Construye la URL del endpoint con los campos seleccionados y filtro de equipos"""
    select = ",".join(campos)
    url = f"{endpoint_base}?$select={select}&$orderby=CreatedDateTime desc"
    
    # Agregar filtro por equipos EXACTOS
    if equipos:
        filtros = " or ".join([f"OwnerTeam eq '{equipo}'" for equipo in equipos])
        url += f"&$filter=({filtros})"
    
    return url

# Cargar configuración
config = cargar_configuracion('config.json')


base_url = config['api']['url']
equipos_gestion_humana_especificos = config['api']['equipos']  

#  CREAR URLs CON FILTRO 
api_url_solicitudes = construir_endpoint(
    f"{base_url}/{config['api']['solicitudes']['endpoint']}",
    config['api']['solicitudes']['campos'],
    equipos_gestion_humana_especificos 
)

api_url_incidentes = construir_endpoint(
    f"{base_url}/{config['api']['incidentes']['endpoint']}",
    config['api']['incidentes']['campos'],
    equipos_gestion_humana_especificos  
)


headers = obtener_headers_api(config)
db_conn = obtener_cadena_conexion(config)

# Diccionarios de mapeo
mapeo_marcas = config['mapeo']['marcas']
mapeo_estados = config['mapeo']['estados']

def normalizar_marca(marca):
    """Normaliza nombres de marcas según el diccionario de mapeo"""
    if not marca:
        return marca
    return mapeo_marcas.get(marca, marca)

def traducir_estado(estado):
    """Traduce el estado del ticket de inglés a español.
    Si el estado no existe en el mapeo, lo retorna tal cual."""
    if not estado:
        return estado
    return mapeo_estados.get(estado, estado)

# CARGAR SEGMENTACIÓN DESDE SQL
print("[INICIO] Conectando a base de datos para cargar segmentación...")
segmentacion = None
try:
    print(f"[DEBUG] Cadena conexión: {db_conn[:50]}...")
    conn_segmentacion = pyodbc.connect(db_conn, timeout=30)
    print("[DEBUG] Conexión exitosa a SQL")
    
    query_segmentacion  
    segmentacion = pd.read_sql(query_segmentacion, conn_segmentacion)
    conn_segmentacion.close()

    execution_logger.info(f"Segmentación cargada desde SQL: {len(segmentacion)} reglas")
    print(f"[OK] Segmentación cargada:  {len(segmentacion)} reglas\n")

except Exception as e:
    error_logger.error(f"Error al cargar segmentación desde SQL: {e}")
    print(f"[ERROR] Error al cargar segmentación: {e}")
    sys.exit(1)

#  FUNCIONES 
def obtener_info_empleado(profile_recid, headers, timeout=30):
    """
    Obtiene información completa del empleado incluyendo VIP y otros campos
    """
    if not profile_recid:
        return None

    url = (
        "https://gco-amc.ivanticloud.com/api/odata/businessobject/Employees"
        f"?$select=DisplayName,VIP,CostCentre,AA_MarcaProceso,AA_UnidadNegocio,OrganizationalUnit"
        f"&$filter=RecId eq '{profile_recid}'"
    )
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json().get("value", [])
            if data:
                return data[0]
    except Exception as e:
        error_logger.error(f"Error al obtener info del empleado {profile_recid}: {e}")
    return None

def extraer_ceco_de_costcentre(cost_centre):
    """Extrae los últimos 7 dígitos del CostCentre"""
    if not cost_centre:
        return None
    match = re.search(r'(\d{7})$', cost_centre)
    return match.group(1) if match else None

def extraer_pos_desde_displayname(displayname):
    """
    Extrae un POS numérico (3 o 4 dígitos) desde el DisplayName
    """
    if not displayname:
        return None

    match = re.search(r'(\d{3,4})', displayname)
    return match.group(1) if match else None

def obtener_datos_segmentacion(info_empleado, segmentacion, email_usuario=None):
    """
    Obtiene TODOS los datos de segmentación usando matching en cascada:
    1. Por CECO (más confiable)
    2. Por UEN + Marca + Gerencia (triple)
    3. Por UEN + Marca (doble)
    4. Regla especial para emails @gco.com.co
    5. Fallback a datos de API
    """
    resultado = {
        'tipo_usuario': 'Sin Clasificar',
        'uen': 'Otros',
        'marca_proceso': 'Otros',
        'organizacion': 'Otros',
        'metodo_match': 'Ninguno'
    }
    if not info_empleado:
        return resultado

    # Datos del empleado de API
    cost_centre = info_empleado.get('CostCentre')
    uen_api = info_empleado.get('AA_UnidadNegocio', '')
    marca_api = normalizar_marca(info_empleado.get('AA_MarcaProceso', ''))
    org_api = info_empleado.get('OrganizationalUnit', '')

    # Ignorar "Default" 
    if org_api == 'Default':
        org_api = ''

    # PRIORIDAD 1: Match por CECO
    if cost_centre:
        ceco_extraido = extraer_ceco_de_costcentre(cost_centre)
        if ceco_extraido:
            match = segmentacion[segmentacion['ceco'] == ceco_extraido]
            if not match.empty:
                row = match.iloc[0]
                resultado['tipo_usuario'] = row.get('Segmentacion', 'Sin Clasificar')
                resultado['uen'] = row.get('UEN')
                resultado['marca_proceso'] = row.get('Marca_Proceso')
                resultado['organizacion'] = row.get('Gerencia')
                resultado['metodo_match'] = 'CECO'
                return resultado

    # PRIORIDAD 2: Match pos
    if info_empleado and 'DisplayName' in info_empleado:
        pos = extraer_pos_desde_displayname(info_empleado.get('DisplayName'))
        if pos:
            match = segmentacion[segmentacion['Pos'] == pos]
            if not match.empty:
                row = match.iloc[0]
                resultado['tipo_usuario'] = row.get('Segmentacion', 'Sin Clasificar')
                resultado['uen'] = row.get('UEN')
                resultado['marca_proceso'] = row.get('Marca_Proceso')
                resultado['organizacion'] = row.get('Gerencia')
                resultado['metodo_match'] = 'POS'
                return resultado

    # PRIORIDAD 3: Match doble (UEN + Marca)
    if marca_api and uen_api:
        match = segmentacion[
            (segmentacion['UEN'] == uen_api) &
            (segmentacion['Marca_Proceso'] == marca_api)
        ]
        if not match.empty:
            row = match.iloc[0]
            resultado['tipo_usuario'] = row.get('Segmentacion', 'Sin Clasificar')
            resultado['uen'] = row.get('UEN')
            resultado['marca_proceso'] = row.get('Marca_Proceso')
            resultado['organizacion'] = row.get('Gerencia')
            resultado['metodo_match'] = 'Doble'
            return resultado

    # PRIORIDAD 4: REGLA ESPECIAL para emails @gco.com.co (ANTES del fallback)
    if email_usuario and '@gco.com.co' in email_usuario.lower():
        resultado['uen'] = uen_api if uen_api else 'Corporativo'
        resultado['marca_proceso'] = marca_api if marca_api else 'Otros'
        resultado['organizacion'] = org_api if org_api and org_api != 'Default' else 'Talento Humano'
        resultado['tipo_usuario'] = 'Administrativo'
        resultado['metodo_match'] = 'Regla_Email'
        return resultado

    # FALLBACK FINAL: Usar datos de API
    resultado['uen'] = uen_api if uen_api else 'Otros'
    resultado['marca_proceso'] = marca_api if marca_api else 'Otros'
    resultado['organizacion'] = org_api if org_api else 'Otros'
    resultado['tipo_usuario'] = 'Otros'
    resultado['metodo_match'] = 'API'

    return resultado

def fetch_all_tickets(url, headers, timeout=30):
    """Función para paginar y obtener todos los tickets"""
    tickets = []
    next_url = url
    page = 0

    execution_logger.info("Iniciando obtención de tickets desde la API")

    while next_url:
        page += 1
        for attempt in range(5):
            try:
                print(f"Obteniendo página {page}...")
                execution_logger.info(f"Llamando a la API - Página {page}")
                resp = requests.get(next_url, headers=headers, timeout=timeout)
                if resp.status_code != 200:
                    raise Exception(f"HTTP {resp.status_code}")
                break
            except Exception as e:
                error_logger.error(f"Error en intento {attempt + 1}: {e}")
                if attempt == 1:
                    raise
                time.sleep(1)

        data = resp.json()
        batch = data.get("value", [])
        tickets.extend(batch)
        print(f"  -> Total acumulado: {len(tickets)} tickets")

        next_url = data.get("@odata.nextLink") or data.get("odata.nextLink")

    execution_logger.info(f"Total de tickets obtenidos: {len(tickets)}")
    return tickets

def main():
    execution_logger.info("===== INICIO DE EJECUCIÓN =====")
    print("\n" + "="*60)
    print("ACTUALIZACIÓN DE MESA DE SERVICIO")
    print("="*60)

    # PROCESAR SOLICITUDES 
    print("\n PROCESANDO SOLICITUDES...")
    procesar_tickets(
        api_url=api_url_solicitudes,  
        tipo_ticket="Solicitud",
        tipo_endpoint="ServiceReqs"
    )
    
    # PROCESAR INCIDENTES 
    print("\n PROCESANDO INCIDENTES...")
    procesar_tickets(
        api_url=api_url_incidentes,
        tipo_ticket="Incidente",
        tipo_endpoint="Incidents"
    )
    
    print("\n" + "="*60)
    print("PROCESO COMPLETADO - SOLICITUDES E INCIDENTES")
    print("="*60)
    
def procesar_tickets(api_url, tipo_ticket, tipo_endpoint):
    """
    Procesa tickets (Solicitudes o Incidentes)
    
    tipo_ticket: "Solicitud" o "Incidente"
    tipo_endpoint: "ServiceReqs" o "Incidents"
    """
    # 1) Obtener tickets
    try:
        tickets = fetch_all_tickets(api_url, headers)
    except Exception as e:
        error_logger.error(f"Error al obtener {tipo_ticket}s: {e}")
        print(f"[ERROR] Error al obtener {tipo_ticket}s: {e}")
        return

    print(f"\n[OK] Total {tipo_ticket}s obtenidos: {len(tickets)}")
    execution_logger.info(f"{tipo_ticket}s obtenidos: {len(tickets)}")

    if not tickets:
        print(f"No hay {tipo_ticket}s para procesar")
        execution_logger.info(f"No hay {tipo_ticket}s para procesar")
        return

    # Mostrar rango de fechas
    fechas = [t.get("CreatedDateTime", "")[:10] for t in tickets if t.get("CreatedDateTime")]
    if fechas:
        print(f"  Rango: {min(fechas)} a {max(fechas)}")

    # 2) Obtener info de empleados únicos
    empleados_unicos = list(set([
        t.get("ProfileLink_RecID")
        for t in tickets
        if t.get("ProfileLink_RecID")
    ]))
    print(f"\nConsultando info de {len(empleados_unicos)} empleados únicos...")
    execution_logger.info(f"Consultando información de {len(empleados_unicos)} empleados")

    cache_empleados = {}
    for i, emp_id in enumerate(empleados_unicos):
        if i % 20 == 0:
            print(f"  Procesados {i}/{len(empleados_unicos)}")
    
        info = obtener_info_empleado(emp_id, headers)
        cache_empleados[emp_id] = info
        
    print("[OK] Info de empleados obtenida\n")
    execution_logger.info(f"Caché de empleados creado: {len(cache_empleados)} registros")
    
    # 3) Conectar a SQL
    try:
        conn = pyodbc.connect(db_conn, timeout=30)
        cursor = conn.cursor()
        execution_logger.info("Conexión a base de datos establecida")
    except Exception as e:
        error_logger.error(f"Error SQL: {e}")
        print(f"[ERROR] Error SQL: {e}")
        return
    
    try:
        registros_procesados = 0
        registros_insertados = 0
        registros_actualizados = 0
        registros_con_error = 0
        print(f"Procesando {tipo_ticket}s...")
    
        for i, t in enumerate(tickets):
            # Campo ID según tipo
            if tipo_endpoint == "ServiceReqs":
                no_servicio = str(t.get("ServiceReqNumber", "")).strip()
            else:  # Incidents
                no_servicio = str(t.get("IncidentNumber", "")).strip()
            
            if not no_servicio:
                continue
    
            try:
                # ---- Obtener info del empleado y datos de segmentación ----
                profile_recid = t.get("ProfileLink_RecID")
                info_empleado = cache_empleados.get(profile_recid) if profile_recid else None
    
                # Obtener TODOS los datos desde segmentación
                email_usuario = t.get("CreatedBy", "")
                datos_seg = obtener_datos_segmentacion(info_empleado, segmentacion, email_usuario)
                
                tipo_usuario = datos_seg['tipo_usuario']
                uen = datos_seg['uen']
                marca_proceso = datos_seg['marca_proceso']
                organizacion = datos_seg['organizacion']
    
                # ---- Verificar si existe ----
                cursor.execute(
                    "SELECT COUNT(*) FROM dbo.hec_PA_MesadeServicio WHERE No_Servicio = ?",
                    (no_servicio,)
                )
                existe = cursor.fetchone()[0] > 0
    
                # ---- Cumplimiento ----
                cumplimiento = None
                if info_empleado:
                    vip = info_empleado.get("VIP")
                    if vip is True:
                        cumplimiento = "NO"
                    elif vip is False:
                        cumplimiento = "SI"
    
                # ---- DiasxSolucion ----
                created = t.get("CreatedDateTime")
                resolved = t.get("ResolvedDateTime")
                diasx = 0  # Default 0
                
                if created and resolved and created != 'nan' and resolved != 'nan':
                    try:
                        created_dt = datetime.fromisoformat(created.replace('Z', '+00:00'))
                        resolved_dt = datetime.fromisoformat(resolved.replace('Z', '+00:00'))
                        
                        dias_totales = (resolved_dt - created_dt).total_seconds() / 86400
                        
                        # FIX: Mínimo 0.5 días para mismo día + fracción horaria
                        if dias_totales < 0.5:
                            diasx = 0.5  # Mínimo medio día
                        else:
                            diasx = max(0.5, round(dias_totales, 1))  # Redondeo 1 decimal
                            
                    except Exception as e:
                        diasx = 0.5  # Default seguro

                        
                # CONCATENAR CATEGORÍA
                if tipo_endpoint == "ServiceReqs":
                    # Solicitudes: AA_Category + AA_SubCategory
                    aa_category = t.get("AA_Category", "")
                    aa_subcategory = t.get("AA_Subcategory", "")
                else:
                    # Incidentes: Category + Subcategory
                    aa_category = t.get("Category", "")
                    aa_subcategory = t.get("Subcategory", "")
                
                # Limpiar valores 
                aa_category = str(aa_category) if aa_category and str(aa_category) != 'nan' else ""
                aa_subcategory = str(aa_subcategory) if aa_subcategory and str(aa_subcategory) != 'nan' else ""
                
                # Construir categoría concatenada
                categoria_partes = ["GH", "Aplicación Talento Humano"]
                
                if aa_category:
                    categoria_partes.append(aa_category)
                
                if aa_subcategory:
                    categoria_partes.append(aa_subcategory)
                
                # Unir todo con puntos
                categoria = ".".join(categoria_partes)
    
                # ---- Ejecutar MERGE ----  
                params = (
                    no_servicio,
    
                    # UPDATE  
                    uen,                        
                    marca_proceso,t.get("OwnerTeam"),t.get("CreatedDateTime"),t.get("ResolvedDateTime"),  
                    t.get("ClosedDateTime"),categoria,t.get("CreatedBy"),t.get("ProfileFullName"),  
                    traducir_estado(t.get("Status")),t.get("Symptom"),cumplimiento,diasx,None,  # ANS                  
                    tipo_ticket,tipo_usuario,organizacion,              

                    # INSERT
                    no_servicio,uen,marca_proceso,t.get("OwnerTeam"),t.get("CreatedDateTime"),
                    t.get("ResolvedDateTime"),t.get("ClosedDateTime"),categoria,t.get("CreatedBy"),
                    t.get("ProfileFullName"),traducir_estado(t.get("Status")),t.get("Symptom"),
                    cumplimiento,diasx,None, tipo_ticket,tipo_usuario, organizacion,
                )
                cursor.execute(query_merge_tickets, params)
                registros_procesados += 1

                if existe:
                    registros_actualizados += 1
                else:
                    registros_insertados += 1

                if registros_procesados % 100 == 0:
                    print(f"  - Procesados: {registros_procesados}/{len(tickets)}")

            except Exception as e:
                registros_con_error += 1
                error_logger.error(f"Error procesando {tipo_ticket} {no_servicio}: {e}")
                print(f"[ERROR] Error en {tipo_ticket} {no_servicio}: {e}")
                
        conn.commit()
        print("\n" + "="*60)
        print(f"RESUMEN - {tipo_ticket.upper()}S")
        print("="*60)
        print(f"Total procesados:  {registros_procesados}")
        print(f"  - Insertados:    {registros_insertados}")
        print(f"  - Actualizados:  {registros_actualizados}")
        if registros_con_error > 0:
            print(f"  - Con errores:   {registros_con_error}")
        print("="*60 + "\n")
        execution_logger.info(f"{tipo_ticket}s - Procesados: {registros_procesados} | Insertados: {registros_insertados} | Actualizados: {registros_actualizados}")
    
    except Exception as e:
        conn.rollback()
        error_logger.error(f"Error crítico al guardar {tipo_ticket}s: {e}")
        print(f"[ERROR] Error al guardar {tipo_ticket}s: {e}")
    finally:
        cursor.close()
        conn.close()
        execution_logger.info("Conexión a base de datos cerrada")
    
if __name__ == "__main__":
    main()
