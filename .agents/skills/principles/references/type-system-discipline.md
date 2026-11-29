# 타입으로 막기 (Type System Discipline)

Make the compiler reject impossible states, mismatched primitives, and unhandled variants.

- **Brand semantic primitives.** If two arguments share a primitive type but mean different things, give each its own type. Validate once at creation.
- **External data is untyped until parsed.** JSON, RPC payloads, CLI args, config, environment variables, and database rows go through a parse function at the boundary that returns the typed model.
- **Derive types from authoritative schemas.** When a schema file owns a shape, derive the type from it instead of hand-rolling a parallel one.

For TypeScript syntax, see the [typescript-best-practices](https://github.com/cursor/plugins/blob/35a90942a7f02e1ebbc2443643179815f2147954/pstack/skills/typescript-best-practices/SKILL.md) skill.

이 저장소에서 Python 타입 규칙은 `docs/development/code-style.md` 「Pyright 사용 룰」과 `docs/development/python.md`가 정본이다. 프론트의 wire 타입은 `backend/openapi.json`에서 생성한 SDK 가 소유하고 손으로 다시 쓰지 않는다(`frontend/docs/development/api-state.md`).
