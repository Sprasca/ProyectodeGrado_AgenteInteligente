"""Errores de los puertos: los lanzan los adaptadores y los entienden los casos de uso."""

from __future__ import annotations


class RepositorioNoDisponibleError(Exception):
    """No hay conexión con la base de datos."""


class CuentaNoSembradaError(Exception):
    """Una partida usa una cuenta del catálogo (data/puc) que no se ha cargado en cuenta_puc."""

    def __init__(self, cuenta: str) -> None:
        self.cuenta = cuenta
        super().__init__(f"La cuenta {cuenta} no está en la base de datos. Ejecute scripts/sembrar_puc.py.")
