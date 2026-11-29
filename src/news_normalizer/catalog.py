def rule(identifier, kind, instructions, criteria=None, source=None, target=None, threshold=0.64, weight=1, required=True, accept=None):
    return {
        "id": identifier, "type": kind, "instructions": instructions, "criteria": criteria or {},
        "sourcePaths": source or ["node.label", "node.description", "node.context"],
        "targetPaths": target or ["preferred.newsArticle.headline", "preferred.newsArticle.description", "mergedNlp.topics"],
        "threshold": threshold, "weight": weight, "required": required,
        "accept": accept or (["true"] if kind == "noul" else []),
    }


def bundle(identifier, name, category, tags, description, rules, threshold=0.65, mode="weighted", weight=1, automatic=False):
    return {
        "id": f"bank:{identifier}", "name": name, "category": category, "tags": tags,
        "description": description, "rules": rules, "passThreshold": threshold,
        "weight": weight, "mode": mode, "autoAssignArticles": automatic,
    }


def built_in_catalog():
    return [
        bundle("tematica", "Relación temática", "Relaciones", ["topics", "similitud", "noticias"],
            "Distingue tema compartido de hecho compartido entre dos documentos.", [
                rule("tema", "noul", "¿Los textos A y B tratan un mismo tema específico, no solo palabras frecuentes?"),
                rule("grado", "choice", "¿Qué relación comprobable tienen A y B?", {
                    "mismo_hecho": "mismo evento documentado", "mismo_tema": "mismo tema, eventos distintos",
                    "diferentes": "no hay vínculo claro"}, threshold=.51, required=False,
                    accept=["mismo_hecho", "mismo_tema"]),
            ]),
        bundle("impacto", "Impacto en mi actividad", "Impacto", ["harinero", "negocio", "sector", "personal"],
            "Evalúa impacto plausible para un perfil profesional, sin suponer causalidad.", [
                rule("afecta", "noul", "¿B describe cambios que podrían afectar materialmente a la actividad o intereses de A?", source=["profile.role", "profile.sector", "profile.interests", "profile.location"], threshold=.7, weight=2),
                rule("tipo", "choice", "¿Qué efecto razonablemente sustentado de B podría darse para A?", {
                    "beneficio": "beneficio documentado", "perjuicio": "riesgo o coste documentado",
                    "mixto": "efectos positivos y negativos", "sin_evidencia": "no hay vínculo sustentado"},
                    source=["profile.role", "profile.interests"], threshold=.52, required=False,
                    accept=["beneficio", "perjuicio", "mixto"]),
            ], threshold=.68, weight=1.5),
        bundle("politica", "¿Es una noticia política?", "Política", ["politica", "gobierno", "estado", "presidente"],
            "Puerta de entrada para distinguir política sustantiva de menciones casuales.", [
                rule("politica", "noul", "¿B tiene como asunto central una decisión pública, institución, norma o conflicto político? Nombrar a un presidente no basta.", threshold=.70),
            ], automatic=True),
        bundle("encuadre", "Orientación del encuadre político", "Política", ["politica", "derecha", "izquierda", "centro", "groundnews", "encuadre"],
            "Clasifica señales del encuadre del texto, no el sesgo editorial histórico del medio.", [
                rule("politica", "noul", "¿B contiene suficiente información política sustantiva para analizar su encuadre?", threshold=.69, weight=2),
                rule("encuadre", "choice", "¿Qué enfoque político predomina explícitamente en la presentación de B? Elige no_determinable si es descriptivo, ambiguo o no hay evidencia suficiente.", {
                    "izquierda": "encuadre que favorece intervencionismo redistributivo, derechos sociales o sindicales, explícito en la voz o selección de hechos del texto",
                    "centro": "encuadre de negociación institucional, reformas moderadas o pluralidad de posiciones documentadas",
                    "derecha": "encuadre que favorece liberalización económica, conservadurismo institucional o menor intervención estatal, explícito en la narración",
                    "mixto": "evidencia de enfoques contrapuestos o alternados",
                    "no_determinable": "no permite inferir el encuadre, texto mayormente informativo o insuficiente"
                }, threshold=.5, weight=2, accept=["izquierda", "centro", "derecha", "mixto"]),
            ], threshold=.62, weight=1.5),
        bundle("politica-actores", "Actores y decisiones públicas", "Política", ["politica", "actores", "gobierno", "leyes"],
            "Separa actor mencionado de quien toma la decisión.", [
                rule("decision", "noul", "¿El texto atribuye una decisión pública concreta a una institución o autoridad identificable?", threshold=.66),
                rule("accion", "choice", "¿Qué clase de acción pública está documentada?", {
                    "propuesta": "anuncio o propuesta sin implementación verificada",
                    "aprobacion": "aprobación formal con fecha o norma",
                    "ejecucion": "implementación de una medida",
                    "revision": "revocación, revisión o suspensión",
                    "sin_dato": "no consta acción verificable"}, required=False, threshold=.5, accept=["propuesta", "aprobacion", "ejecucion", "revision"]),
            ]),
        bundle("politica-cobertura", "Cobertura y lenguaje cargado", "Política", ["politica", "sesgo", "narrativa", "cobertura"],
            "Detecta señales textuales para revisión humana, no puntúa al medio como Ground News.", [
                rule("lenguaje", "noul", "¿B incluye lenguaje emocional, descalificador o aprobatorio presentado por el narrador y no solo como cita atribuida?", threshold=.65),
                rule("contrapunto", "choice", "¿Cómo aparecen perspectivas relevantes dentro de B?", {
                    "multiples": "varias perspectivas identificables",
                    "una": "una sola perspectiva sobre asunto controvertido",
                    "informativo": "descripción sin postura visible",
                    "incierto": "faltan datos para clasificar"}, required=False, threshold=.55, accept=["multiples", "una", "informativo"]),
            ]),
        bundle("politica-posturas", "Posturas citadas frente al autor", "Política", ["politica", "citas", "posicion", "atribucion"],
            "Evita asignar al periodista las posiciones que aparecen únicamente como declaraciones.", [
                rule("voz", "choice", "¿A quién se atribuye la postura política de B?", {
                    "cita": "afirmación atribuida a una fuente o actor",
                    "periodista": "afirmación del narrador o texto editorial",
                    "ambas": "posiciones citadas y propias",
                    "ninguna": "no hay postura identificable"}, threshold=.52, accept=["cita", "periodista", "ambas"]),
            ]),
        bundle("politica-contraste", "Coincidencia y contradicción", "Verificación", ["factcheck", "contradiccion", "politica", "dos-noticias"],
            "Compara afirmaciones sobre el mismo hecho sin presentarlo como verificación externa.", [
                rule("evento", "noul", "¿A y B describen el mismo acontecimiento con actores, lugar y fecha compatibles?", threshold=.7),
                rule("contradiccion", "choice", "¿Cómo se comparan las afirmaciones concretas de A y B?", {
                    "coinciden": "ambos textos sostienen la misma afirmación verificable",
                    "contradicen": "atribuyen hechos incompatibles entre sí",
                    "complementan": "aportan detalles diferentes compatibles",
                    "no_comparable": "no hay afirmación equivalente comparable"}, threshold=.55, required=False,
                    accept=["coinciden", "contradicen", "complementan"]),
            ]),
        bundle("pais-impacto", "País afectado por medida", "Geopolítica", ["pais", "ecuador", "geopolitica", "afecta"],
            "Distingue país mencionado de territorio realmente afectado.", [
                rule("territorio", "noul", "¿B documenta efectos, medidas u operaciones que se aplican en el país o territorio A?", source=["profile.country", "node.label"], threshold=.7),
                rule("efecto", "choice", "¿Qué vínculo con el país A está documentado en B?", {
                    "medida": "aplicación de una medida o política",
                    "economia": "comercio, precios, inversión o empleo",
                    "seguridad": "seguridad, conflicto o emergencias",
                    "mencion": "solo se menciona sin efecto demostrado"}, threshold=.5, required=False,
                    accept=["medida", "economia", "seguridad"]),
            ]),
        bundle("pais-relacion", "Relaciones entre países", "Geopolítica", ["pais", "relaciones", "comercio", "diplomacia"],
            "Evalúa acciones bilaterales concretas entre territorios o gobiernos.", [
                rule("bilateral", "noul", "¿B describe una relación o acción concreta entre los países indicados en A?", threshold=.7),
                rule("canal", "choice", "¿Qué tipo de vínculo internacional se observa?", {
                    "comercial": "comercio, inversiones o aranceles",
                    "diplomatico": "acuerdos o tensiones diplomáticas",
                    "seguridad": "defensa, frontera o cooperación de seguridad",
                    "otro": "vínculo sin clasificación suficiente"}, threshold=.52, required=False,
                    accept=["comercial", "diplomatico", "seguridad"]),
            ]),
        bundle("nvidia", "Acciones verificables de NVIDIA", "Empresas", ["nvidia", "chips", "ia", "empresa", "acciones"],
            "Diferencia anuncios, acuerdos, resultados y regulaciones que afectan a NVIDIA.", [
                rule("relevante", "noul", "¿B informa una acción verificable de NVIDIA o una medida que la afecta directamente, no solo menciona la empresa?", source=["profile.company", "node.label"], threshold=.68, weight=2),
                rule("accion", "choice", "¿Qué acción relacionada con NVIDIA describe B principalmente?", {
                    "producto": "lanzamiento o desarrollo de producto o plataforma",
                    "alianza": "acuerdo, cliente o colaboración empresarial",
                    "finanzas": "resultados, previsiones o inversión",
                    "regulacion": "restricción, exportación, investigación o norma",
                    "mencion": "mención incidental o evidencia insuficiente"}, threshold=.5, accept=["producto", "alianza", "finanzas", "regulacion"]),
            ], threshold=.66),
        bundle("empresa-impacto", "Impacto económico en empresa", "Empresas", ["empresa", "nvidia", "finanzas", "afecta", "mercado"],
            "Identifica mecanismos de afectación explícitos sin inferir cambios bursátiles.", [
                rule("impacto", "noul", "¿La noticia B describe un mecanismo concreto que afecta a la actividad, costes, mercado o cadena de suministro de A?", threshold=.7),
                rule("direccion", "choice", "¿Qué dirección de impacto está mejor documentada?", {
                    "positivo": "beneficio documentado o oportunidad directa",
                    "negativo": "riesgo, coste o restricción concreta",
                    "mixto": "impactos de ambas direcciones",
                    "desconocido": "no hay evidencia suficiente"}, threshold=.52, required=False,
                    accept=["positivo", "negativo", "mixto"]),
            ]),
        bundle("comercio-regulacion", "Regulaciones y sectores", "Economía", ["regulacion", "bancos", "industria", "empresa", "derecho"],
            "Vincula políticas a sectores económicos específicos.", [
                rule("aplica", "noul", "¿B describe una norma o decisión aplicable directamente al sector o actividad de A?", threshold=.7),
                rule("estado", "choice", "¿En qué fase está la regulación?", {
                    "propuesta": "propuesta sin aprobar",
                    "vigente": "norma aprobada o en vigor",
                    "implementacion": "fase de cumplimiento o transición",
                    "incierto": "no se acredita estado de la norma"}, threshold=.5, required=False,
                    accept=["propuesta", "vigente", "implementacion"]),
            ]),
        bundle("intensidad-impacto", "Intensidad de impacto comprobable", "Impacto", ["peso", "gravedad", "impacto", "escala", "score"],
            "Escala ordinal de alcance documentado, no cuantifica riesgo real ni causalidad.", [
                rule("intensidad", "score", "Según lo descrito en B, ¿qué magnitud de impacto directo podría tener para A?", ["ninguno", "leve", "moderado", "alto"], threshold=.52, accept=["moderado", "alto"]),
            ], threshold=.54),
        bundle("solidez-evidencia", "Solidez de evidencia textual", "Verificación", ["fuentes", "hechos", "citas", "evidencia", "score"],
            "Diferencia afirmaciones sin respaldo de datos y fuentes documentadas dentro del texto.", [
                rule("evidencia", "score", "¿Qué nivel de evidencia explícita incluye B sobre su afirmación principal?", ["sin_dato", "testimonio", "fuente_identificada", "documento_o_dato"], threshold=.52, accept=["fuente_identificada", "documento_o_dato"]),
            ], threshold=.54),
        bundle("hechos-fechas", "Eventos, fechas y lugares", "Verificación", ["fecha", "evento", "lugar", "contexto"],
            "Coteja datos estructurados para comprobar coincidencia temporal y geográfica.", [
                rule("evento", "noul", "¿A y B identifican el mismo evento concreto y presentan fechas y localización compatibles?", threshold=.68),
            ]),
    ]
