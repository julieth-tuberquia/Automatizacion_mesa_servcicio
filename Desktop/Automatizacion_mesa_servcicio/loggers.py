import logging
import os
import json
from datetime import datetime

def load_config(file_path):
    """Carga la configuración desde un archivo JSON."""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"El archivo de configuración no se encontró en: {os.path.abspath(file_path)}")
    
    with open(file_path, 'r') as f:
        return json.load(f)
def setup_logging(config_file='config.json'):
    config = load_config(config_file)

    BASE_LOG_DIR = os.path.expandvars(config.get('logs', {}).get('base_log_dir', 'logs'))
    LOG_DIR_EJECUCION = os.path.join(BASE_LOG_DIR, config["logs"]["log_dirs"]["log_ejecucion"])
    LOG_DIR_APLICACION = os.path.join(BASE_LOG_DIR, config["logs"]["log_dirs"]["log_aplicacion"])

    
    # Asegurarse de que los directorios existen
    os.makedirs(LOG_DIR_EJECUCION, exist_ok=True)
    os.makedirs(LOG_DIR_APLICACION, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")

    # Configurar el logger para la ejecución
    execution_logger = logging.getLogger("execution_logger")
    execution_logger.setLevel(logging.INFO)
    
    # Archivo de log de ejecución
    execution_handler = logging.FileHandler(f"{LOG_DIR_EJECUCION}/log_ejecucion_{timestamp}.log")
    execution_handler.setLevel(logging.INFO)
    execution_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    execution_handler.setFormatter(execution_formatter)
    execution_logger.addHandler(execution_handler)
    
    # Handler para la consola
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    console_handler.setFormatter(console_formatter)
    execution_logger.addHandler(console_handler)

    # Configurar el logger para los errores
    app_logger = logging.getLogger("app_logger")
    app_logger.setLevel(logging.ERROR)
    
    # Archivo de log de aplicación (errores)
    error_handler = logging.FileHandler(f"{LOG_DIR_APLICACION}/log_aplicacion_{timestamp}.log")
    error_handler.setLevel(logging.ERROR)
    error_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    error_handler.setFormatter(error_formatter)
    app_logger.addHandler(error_handler)
    
    return execution_logger, app_logger





