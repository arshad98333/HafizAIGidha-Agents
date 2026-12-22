# Thin wrapper for make users; the real logic is cross-platform in scripts/ghidha.py.
.PHONY: all clean check eval golden up
all clean check eval golden up:
	uv run python scripts/ghidha.py $@
