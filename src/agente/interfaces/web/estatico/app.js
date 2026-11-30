// Interfaz web del Agente PUC. Sin dependencias además de htmx, y sin eval (la política de contenido lo bloquea).
//
// 1. Sesión: mientras el usuario escribe en un formulario, se renueva (POST /web/sesion/renovar) a lo sumo cada
//    data-renovar-ms, para que no se cierre por inactividad mientras se está usando.
// 2. Borradores: lo que se escribe en un formulario con data-borrador se guarda en sessionStorage (solo esta
//    pestaña) y se recupera al volver a la pantalla, por ejemplo después de iniciar sesión otra vez. Se borra
//    cuando el servidor acepta el formulario.
// 3. Actualización automática: los elementos con data-sondeo no se actualizan mientras la pestaña está oculta, y
//    se actualizan al volver a ella.
// 4. Corrección del asiento (form[data-cuadre]): mientras el contador edita las partidas, la suma de débitos y de
//    créditos y si cuadran (pesos.js); el botón de guardar se habilita solo si cuadra. El servidor valida igual.
(function () {
  "use strict";

  var cuerpo = document.body;
  var csrf = cuerpo.dataset.csrf || "";
  var renovarMs = parseInt(cuerpo.dataset.renovarMs || "0", 10);
  var ultimaRenovacion = Date.now();

  // --- 1. Renovar la sesión mientras se escribe ------------------------------------------------------------
  function renovarSesion() {
    if (!csrf || !renovarMs || Date.now() - ultimaRenovacion < renovarMs) {
      return;
    }
    ultimaRenovacion = Date.now();
    fetch("/web/sesion/renovar", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": csrf, "HX-Request": "true" },
    }).then(function (respuesta) {
      var destino = respuesta.headers.get("HX-Redirect");
      if (respuesta.status === 401 && destino) {
        window.location.href = destino; // el borrador ya quedó guardado
      }
    });
  }

  // --- 2. Borradores -----------------------------------------------------------------------------------------
  function claveBorrador(formulario) {
    return "borrador:" + window.location.pathname + ":" + formulario.dataset.borrador;
  }

  function camposGuardables(formulario) {
    return Array.prototype.filter.call(formulario.elements, function (campo) {
      return campo.name && campo.name !== "csrf" && ["file", "password", "hidden", "submit", "button"].indexOf(campo.type) < 0;
    });
  }

  function guardarBorrador(formulario) {
    var datos = camposGuardables(formulario).map(function (campo) {
      return [campo.name, campo.type === "checkbox" || campo.type === "radio" ? campo.checked : campo.value];
    });
    try {
      sessionStorage.setItem(claveBorrador(formulario), JSON.stringify(datos));
    } catch (e) {
      /* sin almacenamiento: no se guarda el borrador */
    }
  }

  function borrarBorrador(formulario) {
    try {
      sessionStorage.removeItem(claveBorrador(formulario));
    } catch (e) {
      /* nada que borrar */
    }
  }

  function recuperarBorrador(formulario) {
    var guardado = null;
    try {
      guardado = JSON.parse(sessionStorage.getItem(claveBorrador(formulario)) || "null");
    } catch (e) {
      guardado = null;
    }
    if (!guardado) {
      return;
    }
    // Las partidas del asiento: tantas filas como tenía el borrador; los campos con el mismo nombre, en orden.
    var filas = guardado.filter(function (par) { return par[0] === "cuenta"; }).length;
    while (formulario.querySelector("template[data-plantilla-partida]") && contarPartidas(formulario) < filas) {
      agregarPartida(formulario);
    }
    var porNombre = {};
    camposGuardables(formulario).forEach(function (campo) {
      (porNombre[campo.name] = porNombre[campo.name] || []).push(campo);
    });
    guardado.forEach(function (par) {
      var campo = (porNombre[par[0]] || []).shift();
      if (!campo) {
        return;
      }
      if (campo.type === "checkbox" || campo.type === "radio") {
        campo.checked = par[1];
      } else {
        campo.value = par[1];
      }
    });
    var nota = document.createElement("p");
    nota.className = "aviso info";
    nota.textContent = "Se recuperó lo que estaba escribiendo antes de salir de esta pantalla.";
    formulario.insertBefore(nota, formulario.firstChild);
    formulario.dispatchEvent(new Event("input", { bubbles: true }));
  }

  document.addEventListener("input", function (evento) {
    var formulario = evento.target.form || evento.target.closest && evento.target.closest("form");
    if (!formulario) {
      return;
    }
    renovarSesion();
    if (formulario.dataset.borrador) {
      guardarBorrador(formulario);
    }
  });

  document.addEventListener("htmx:afterRequest", function (evento) {
    var formulario = evento.detail.elt;
    if (formulario && formulario.dataset && formulario.dataset.borrador && evento.detail.successful) {
      borrarBorrador(formulario);
    }
  });

  // --- 3. Actualización automática solo con la pestaña visible ----------------------------------------------
  document.addEventListener("htmx:beforeRequest", function (evento) {
    var elemento = evento.detail.elt;
    if (document.hidden && elemento && elemento.hasAttribute && elemento.hasAttribute("data-sondeo")) {
      evento.preventDefault();
    }
  });

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && window.htmx) {
      document.querySelectorAll("[data-sondeo]").forEach(function (elemento) {
        window.htmx.trigger(elemento, "refrescar");
      });
    }
  });

  // --- 4. Partidas y cuadre del asiento -----------------------------------------------------------------------
  function contarPartidas(formulario) {
    return formulario.querySelectorAll("[data-partida]").length;
  }

  function agregarPartida(formulario) {
    var plantilla = formulario.querySelector("template[data-plantilla-partida]");
    var destino = formulario.querySelector("[data-partidas]");
    if (plantilla && destino) {
      destino.appendChild(plantilla.content.cloneNode(true));
    }
  }

  function actualizarCuadre(formulario) {
    var partidas = Array.prototype.map.call(formulario.querySelectorAll("[data-partida]"), function (fila) {
      return {
        naturaleza: fila.querySelector("[name=naturaleza]").value,
        valor: fila.querySelector("[name=valor]").value,
      };
    });
    var cuadre = Pesos.cuadre(partidas);
    var resumen = formulario.querySelector("[data-cuadre-resumen]");
    var estado = formulario.querySelector("[data-cuadre-estado]");
    var boton = formulario.querySelector("[data-cuadre-guardar]");
    if (resumen) {
      resumen.textContent = "Débitos: " + Pesos.formato(cuadre.debitos) + " · Créditos: " + Pesos.formato(cuadre.creditos);
    }
    var mensaje;
    if (cuadre.invalidos) {
      mensaje = "Hay valores que no se entienden: escríbalos como 1.190.000 o 1.190.000,50 (mayores que cero).";
    } else if (cuadre.partidas < 2) {
      mensaje = "Faltan partidas: un asiento tiene al menos dos.";
    } else if (cuadre.diferencia !== 0) {
      mensaje = "El asiento no cuadra: diferencia de " + Pesos.formato(Math.abs(cuadre.diferencia)) + ".";
    } else {
      mensaje = "El asiento cuadra.";
    }
    if (estado) {
      estado.textContent = mensaje;
      estado.className = "cuadre " + (cuadre.cuadra ? "cuadrado" : "descuadrado");
    }
    if (boton) {
      boton.disabled = !cuadre.cuadra;
    }
  }

  document.addEventListener("input", function (evento) {
    var formulario = evento.target.closest && evento.target.closest("form[data-cuadre]");
    if (formulario) {
      actualizarCuadre(formulario);
    }
  });

  document.addEventListener("change", function (evento) {
    var formulario = evento.target.closest && evento.target.closest("form[data-cuadre]");
    if (formulario) {
      actualizarCuadre(formulario);
    }
  });

  document.addEventListener("click", function (evento) {
    var agregar = evento.target.closest && evento.target.closest("[data-agregar-partida]");
    var quitar = evento.target.closest && evento.target.closest("[data-quitar-partida]");
    var formulario = (agregar || quitar) && (agregar || quitar).closest("form");
    if (!formulario) {
      return;
    }
    evento.preventDefault();
    if (agregar) {
      agregarPartida(formulario);
    } else {
      quitar.closest("[data-partida]").remove();
    }
    if (formulario.dataset.borrador) {
      guardarBorrador(formulario);
    }
    actualizarCuadre(formulario);
  });

  function iniciar() {
    document.querySelectorAll("form[data-borrador]").forEach(recuperarBorrador);
    document.querySelectorAll("form[data-cuadre]").forEach(actualizarCuadre);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
