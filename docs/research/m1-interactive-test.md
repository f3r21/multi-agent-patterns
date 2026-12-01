# Prueba interactiva M1 (2026-12-01, Claude Code v2.1.333)

Primera corrida real del plugin (`claude --plugin-dir ./plugin`) sobre el fixture textkit. Flujo: `build-verify` → `/verify` → edición → `TaskCompleted`. La hizo Fernando en su terminal; aquí solo se resumen los hallazgos.

| Hallazgo | Resultado | Acción |
|---|---|---|
| Stale verdict | ✅ Una edición posterior al PASS bloqueó `TaskCompleted` con `Stale verdict` | Ninguna |
| Veredicto descartado por `__pycache__` | ❌ Falso negativo. El verifier corrió los tests y Python escribió `__pycache__/*.pyc` sin trackear (el fixture no tenía `.gitignore`). `diff_hash` cambió y el hook descartó el veredicto con "the code changed during verification" | `hash_exclude` en `plugin/hooks/config.json`, aplicado a los untracked y al pathspec de `git diff`; tests de regresión en `test_diff_hash.py`; el scaffold de textkit crea `.gitignore` con `__pycache__/` (ADR-0001) |
| El lead editó con `sed -i` vía Bash | ⚠️ El patrón 1 no restringe cómo edita el builder, así que la edición no se bloqueó. El hash del diff sí la detectó | Ninguna en M1. Confirma que la integridad depende del hash, no de qué tool hizo el cambio |
| `run_id` = `session_id` entre corridas seguidas | ⚠️ Una segunda corrida en la misma sesión reutilizó el `run_id` y sobrescribió el estado de la anterior (se pierden el veredicto y las iteraciones) | Pendiente en ADR-0008 (*Hardening for M2*) |

## Lecciones
- Correr los tests es parte de verificar, así que todo lo que generen los tests tiene que quedar fuera del hash. Ignorar todos los untracked tampoco sirve: un archivo nuevo del builder tiene que contar.
- Un fixture sin `.gitignore` es un caso real, porque los repos de usuarios no siempre lo tienen. Por eso la exclusión vive en el plugin y no depende del `.gitignore`.
