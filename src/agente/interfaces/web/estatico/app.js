// Interfaz web del Agente PUC. Sin dependencias además de htmx, y sin eval (la política de contenido lo bloquea).
//
// 1. Sesión: mientras el usuario escribe en un formulario, se renueva (POST /web/sesion/renovar) a lo sumo cada
//    data-renovar-ms, para que no se cierre por inactividad mientras se está usando.
// 2. Borradores: lo que se escribe en un formulario con data-borrador se guarda en sessionStorage (solo esta
//    pestaña) y se recupera al volver a la pantalla, por ejemplo después de iniciar sesión otra vez. Se borra
//    cuando el servidor acepta el formulario.
// 3. Actualización automática: los elementos con data-sondeo no se actualizan mientras la pestaña está oculta, y
//    se actualizan al volver a ella.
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
    // Los campos con el mismo nombre (las partidas del asiento) se recuperan en orden.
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

  function iniciar() {
    document.querySelectorAll("form[data-borrador]").forEach(recuperarBorrador);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
