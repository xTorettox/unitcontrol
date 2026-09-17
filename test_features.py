import os
import sys

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

_app_dir = os.path.dirname(os.path.abspath(__file__))
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

from modules.validators import normalize_patente, is_valid_patente, validate_patente_detailed, format_patente_display
from database.connection import get_db
from modules.dashboard_view import build_excel_export_bytes

def test_all():
    print("=== 1. TEST VALIDADOR DE PATENTES ===")
    test_plates = [
        ("af 123 zz", True, "AF123ZZ"),
        ("AE-452-CD", True, "AE452CD"),
        ("abc 123", True, "ABC123"),
        ("AD 311 ZZ", True, "AD311ZZ"),
        ("123456", False, "123456"),
        ("AA11AA", False, "AA11AA"),
        ("ABCD123", False, "ABCD123"),
        ("", False, "")
    ]
    for raw, expected_valid, expected_norm in test_plates:
        norm = normalize_patente(raw)
        val = is_valid_patente(raw)
        ok, clean, msg = validate_patente_detailed(raw)
        assert norm == expected_norm, f"Failed norm: {raw} -> {norm} != {expected_norm}"
        assert val == expected_valid, f"Failed val: {raw} -> {val} != {expected_valid}"
        print(f"  ✓ '{raw}' -> Normalizada: '{norm}', Válida: {val}, Display: '{format_patente_display(raw)}'")
    print("Validador de patentes OK!\n")

    print("=== 2. TEST BASE DE DATOS Y USUARIOS ===")
    db = get_db()
    users = db.get_all_users()
    print(f"  Total usuarios en BD: {len(users)}")
    user_roles = {u['email']: u['role'] for u in users}
    assert "fcendra@sullair.com.ar" in user_roles
    assert "ltoto@sullair.com.ar" in user_roles
    assert "inspector@sullair.com.ar" in user_roles
    print(f"  ✓ Usuario admin: fcendra ({user_roles['fcendra@sullair.com.ar']})")
    print(f"  ✓ Usuario CASS: ltoto ({user_roles['ltoto@sullair.com.ar']})")
    print(f"  ✓ Usuario genérico: inspector ({user_roles['inspector@sullair.com.ar']})")
    print("Usuarios OK!\n")

    print("=== 3. TEST VEHÍCULOS Y PREVENCIÓN DE DUPLICADOS ===")
    # Crear vehículo con espacios y minúsculas
    vid = db.create_vehicle({
        "interno": "INT-TEST-01",
        "patente": " ag 999 zz ",
        "marca": "Toyota",
        "modelo": "Hilux",
        "km_actual": 10000
    })
    v_found = db.get_vehicle_by_patente("AG999ZZ")
    assert v_found is not None
    assert v_found["patente"] == "AG999ZZ"
    print(f"  ✓ Vehículo creado y normalizado: {v_found['interno']} ({v_found['patente']})")

    # Intentar crear de nuevo con la misma patente con diferente formato de espacios
    vid2 = db.create_vehicle({
        "interno": "INT-TEST-01-DUP",
        "patente": "ag-999-zz",
        "marca": "Toyota",
        "modelo": "Hilux 4x4",
        "km_actual": 12000
    })
    assert vid == vid2, "No debe duplicar vehículo, debe retornar el mismo ID y actualizar"
    v_updated = db.get_vehicle_by_id(vid)
    assert v_updated["km_actual"] == 12000
    print(f"  ✓ Control de duplicado exitoso: mismo ID ({vid}) y Km actualizado a {v_updated['km_actual']}")
    print("Vehículos y prevención de duplicados OK!\n")

    print("=== 4. TEST REPORTES RÁPIDOS (DESVÍOS) ===")
    qr_id = db.save_quick_report({
        "fecha": "2026-09-16",
        "fecha_hora": "2026-09-16 20:30:00",
        "user_id": "u-test",
        "user_name": "Carlos Inspector",
        "vehicle_id": vid,
        "interno": "INT-TEST-01",
        "patente": "AG999ZZ",
        "marca": "Toyota",
        "modelo": "Hilux",
        "km": 12500,
        "tipo": "correctivo",
        "categoria": "💡 Luces / Ópticas",
        "descripcion": "Foco delantero izquierdo quemado en ruta."
    }, photos=[{"item_name": "Luces", "file_name": "foco.jpg", "image_base64": "MOCK_B64", "caption": "Foco"}])

    assert qr_id is not None
    qrs = db.get_quick_reports(vehicle_id=vid)
    assert len(qrs) > 0
    assert qrs[0]["categoria"] == "💡 Luces / Ópticas"
    assert qrs[0]["status"] == "pendiente"
    print(f"  ✓ Reporte rápido guardado con ID: {qr_id} (Estado: {qrs[0]['status']})")

    # Actualizar estado por CASS
    db.update_quick_report_status(qr_id, "resuelto", "Se cambió la lámpara H4 en taller central", "Lourdes Toto")
    qr_updated = db.get_quick_report_by_id(qr_id)
    assert qr_updated["status"] == "resuelto"
    assert "lámpara H4" in qr_updated["resolucion_notas"]
    print(f"  ✓ Estado de desvío actualizado a: {qr_updated['status']} con notas: '{qr_updated['resolucion_notas']}'")
    print("Reportes rápidos OK!\n")

    print("=== 5. TEST CARGA MASIVA DE VEHÍCULOS ===")
    bulk_data = [
        {"interno": "INT-201", "patente": "ae 111 bb", "marca": "Ford", "modelo": "Ranger", "km_actual": 30000, "vtv_vencimiento": "2027-01-10", "seguro_vencimiento": "2027-01-10", "seguro_poliza": "La Segunda"},
        {"interno": "INT-202", "patente": "AF 222 CC", "marca": "Toyota", "modelo": "Yaris", "km_actual": 15000, "vtv_vencimiento": "2027-02-15", "seguro_vencimiento": "2027-02-15", "seguro_poliza": "Allianz"}
    ]
    res_bulk = db.bulk_create_vehicles(bulk_data)
    print(f"  ✓ Carga masiva procesada: Creados={res_bulk['created']}, Actualizados={res_bulk['updated']}, Errores={len(res_bulk['errors'])}")
    assert res_bulk['total_processed'] == 2
    v201 = db.get_vehicle_by_patente("AE111BB")
    assert v201 is not None and v201["patente"] == "AE111BB"
    print("Carga masiva OK!\n")

    print("=== 6. TEST EXPORTACIÓN EXCEL (.xlsx) ===")
    inspections = db.get_inspections()
    quick_reps = db.get_quick_reports()
    veh_list = db.get_vehicles()
    excel_data = build_excel_export_bytes(inspections, quick_reps, veh_list)
    assert len(excel_data) > 1000
    print(f"  ✓ Archivo Excel generado correctamente ({len(excel_data):,} bytes)")
    print("Exportación Excel OK!\n")

    print("🎉 ¡TODOS LOS TESTS PASARON EXITOSAMENTE!")

if __name__ == "__main__":
    test_all()
