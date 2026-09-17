import re
from typing import Tuple, Optional


def normalize_patente(patente: str) -> str:
    """
    Normaliza una patente eliminando todos los espacios, guiones y caracteres no alfanuméricos,
    convirtiéndola a mayúsculas.
    Ejemplo: ' af 123 zz ' -> 'AF123ZZ', ' abc-123 ' -> 'ABC123'.
    """
    if not patente:
        return ""
    return re.sub(r'[^A-Za-z0-9]', '', str(patente)).upper().strip()


def is_valid_patente(patente: str) -> bool:
    """
    Valida si la patente cumple con los formatos legales de la República Argentina:
    1. Formato Tradicional: 3 letras + 3 dígitos (Ej: AAA111, ABC123).
    2. Formato Mercosur: 2 letras + 3 dígitos + 2 letras (Ej: AA111AA, AF123ZZ, AE452CD).
    """
    clean = normalize_patente(patente)
    if not clean:
        return False
    
    # Formato Clásico: 3 letras seguidas de 3 números
    pattern_clasico = r'^[A-Z]{3}[0-9]{3}$'
    # Formato Mercosur: 2 letras, 3 números, 2 letras
    pattern_mercosur = r'^[A-Z]{2}[0-9]{3}[A-Z]{2}$'
    
    return bool(re.match(pattern_clasico, clean) or re.match(pattern_mercosur, clean))


def format_patente_display(patente: str) -> str:
    """
    Formatea la patente para una lectura visual clara y prolija.
    'AF123ZZ' -> 'AF 123 ZZ'
    'ABC123' -> 'ABC 123'
    """
    clean = normalize_patente(patente)
    if re.match(r'^[A-Z]{2}[0-9]{3}[A-Z]{2}$', clean):
        return f"{clean[:2]} {clean[2:5]} {clean[5:]}"
    elif re.match(r'^[A-Z]{3}[0-9]{3}$', clean):
        return f"{clean[:3]} {clean[3:]}"
    return clean


def validate_patente_detailed(patente: str) -> Tuple[bool, str, str]:
    """
    Devuelve (es_valida, patente_normalizada, mensaje_error).
    """
    clean = normalize_patente(patente)
    if not clean:
        return False, "", "La patente no puede estar vacía."
    
    if len(clean) not in [6, 7]:
        return False, clean, f"Longitud de patente inválida ({len(clean)} caracteres). Debe tener 6 caracteres (Ej: ABC123) o 7 caracteres (Ej: AF123ZZ)."
    
    if not is_valid_patente(clean):
        return False, clean, f"Formato de patente no reconocido ('{clean}'). Debe ser formato tradicional 'AAA111' o formato Mercosur 'AA111AA'."
    
    return True, clean, ""
