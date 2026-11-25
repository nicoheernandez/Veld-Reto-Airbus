"""Tests del auditor (puesto 2). Sin red: el LLM se sustituye por un doble."""

import json

from src.agentes import auditor
from src.agentes.comun import cargar_fixture
from src.esquemas import Clausula


def _normativa(tmp_path, clausulas: list[dict]):
    ruta = tmp_path / "normativa.json"
    ruta.write_text(json.dumps(clausulas, ensure_ascii=False), encoding="utf-8")
    return ruta


def test_normas_isior_solo_puntos_200_260_de_tipo_norma(tmp_path):
    base = [c.model_dump(mode="json") for c in cargar_fixture("clausulas_ejemplo", Clausula)]
    extra = [
        {"id": "IS.I.OR.100", "titulo": "Scope", "texto": "x", "tipo": "norma", "parte": "IS.I.OR", "fuente": "t"},
        {"id": "IS.D.OR.205", "titulo": "Otra Part", "texto": "x", "tipo": "norma", "parte": "IS.D.OR", "fuente": "t"},
    ]
    normas = auditor.normas_isior(_normativa(tmp_path, base + extra))
    ids = [c.id for c in normas]
    assert ids == sorted(ids)
    assert all(auditor.RE_PUNTO_ISIOR.match(i) for i in ids)
    assert "AMC1 IS.I.OR.245" not in ids and "IS.I.OR.100" not in ids and "IS.D.OR.205" not in ids
    assert {"IS.I.OR.205", "IS.I.OR.245"} <= set(ids)
