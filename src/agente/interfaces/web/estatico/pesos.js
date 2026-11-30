// Pesos colombianos en la pantalla: la misma regla de agente/interfaces/web/formato.py (leer_pesos y pesos).
// Se trabaja en centavos enteros para no perder precisión al sumar.
var Pesos = (function () {
  "use strict";

  // Texto del contador → centavos (entero), o null si no es un valor en pesos con hasta dos decimales.
  // La coma es el separador decimal. Sin coma, un punto seguido de exactamente tres dígitos separa miles.
  function leer(texto) {
    var limpio = String(texto || "").replace(/\$/g, "").replace(/[\s ]/g, "");
    if (!limpio || !/^-?[\d.,]+$/.test(limpio)) {
      return null;
    }
    var normal;
    if (limpio.indexOf(",") >= 0) {
      var partes = limpio.split(",");
      if (partes.length !== 2) {
        return null;
      }
      normal = partes[0].replace(/\./g, "") + "." + partes[1];
    } else {
      var grupos = limpio.split(".");
      var miles = grupos.length > 1 && grupos.slice(1).every(function (g) { return g.length === 3; });
      if (miles) {
        normal = grupos.join("");
      } else if (grupos.length <= 2) {
        normal = limpio;
      } else {
        return null;
      }
    }
    var coincide = /^(-?)(\d*)(?:\.(\d*))?$/.exec(normal);
    if (!coincide || (!coincide[2] && !coincide[3])) {
      return null;
    }
    var decimales = coincide[3] || "";
    if (decimales.length > 2) {
      return null;
    }
    var centavos = parseInt(coincide[2] || "0", 10) * 100 + parseInt((decimales + "00").slice(0, 2), 10);
    return coincide[1] === "-" ? -centavos : centavos;
  }

  // Centavos → "$ 1.190.000" o "$ 1.190.000,50".
  function formato(centavos) {
    var signo = centavos < 0 ? "-" : "";
    var absoluto = Math.abs(centavos);
    var entero = Math.floor(absoluto / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    var resto = absoluto % 100;
    return signo + "$ " + entero + (resto ? "," + (resto < 10 ? "0" : "") + resto : "");
  }

  // Partidas [{naturaleza: "DEBITO" | "CREDITO", valor: "texto"}] → el cuadre del asiento.
  // Las filas sin valor no cuentan. Cuadra si hay al menos dos partidas, todas válidas y positivas, y
  // débitos = créditos.
  function cuadre(partidas) {
    var resultado = { debitos: 0, creditos: 0, partidas: 0, invalidos: 0 };
    partidas.forEach(function (p) {
      if (!String(p.valor || "").trim()) {
        return;
      }
      var centavos = leer(p.valor);
      if (centavos === null || centavos <= 0) {
        resultado.invalidos += 1;
        return;
      }
      resultado.partidas += 1;
      if (p.naturaleza === "DEBITO") {
        resultado.debitos += centavos;
      } else {
        resultado.creditos += centavos;
      }
    });
    resultado.diferencia = resultado.debitos - resultado.creditos;
    resultado.cuadra = resultado.invalidos === 0 && resultado.partidas >= 2 && resultado.diferencia === 0;
    return resultado;
  }

  return { leer: leer, formato: formato, cuadre: cuadre };
})();

if (typeof module !== "undefined" && module.exports) {
  module.exports = Pesos;
}
