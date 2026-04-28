# Scuffers AI Ops Control Tower

Copiloto operativo para Scuffers durante un lanzamiento de alta demanda. La app no es solo un dashboard: carga CSVs, cruza pedidos, clientes, inventario, soporte y campañas, detecta riesgos y devuelve **máximo 10 acciones prioritarias** con evidencia, owner, confianza y clasificación entre automatización segura y ticket para agente humano.

## Problema que resuelve

En un drop con alta demanda, las señales críticas aparecen dispersas: pedidos en `payment_review`, clientes VIP, tickets urgentes, stock bajo, campañas empujando SKUs con poca disponibilidad y valores de pedido inconsistentes. Esta torre de control decide qué hacer ahora:

- Priorizar pedidos con riesgo operativo.
- Detectar clientes importantes que podrían tener mala experiencia.
- Proteger productos con riesgo de rotura de stock.
- Pausar, limitar o revisar campañas que están presionando inventario.
- Ordenar tickets de soporte por urgencia real.
- Crear tickets humanos con resumen, solución sugerida, evidencia y SLA.
- Preparar acciones automatizables sin ejecutar cambios externos reales.

## Estructura

```text
scuffers_ai_ops/
  app.py
  data_loader.py
  scoring.py
  action_engine.py
  decision_classifier.py
  ticket_generator.py
  ai_client.py
  schemas.py
  utils.py
  requirements.txt
  README.md
  data/
    orders.csv
    order_items.csv
    customers.csv
    inventory.csv
    support_tickets.csv
    campaigns.csv
```

## Cómo ejecutar

```bash
cd scuffers_ai_ops
pip install -r requirements.txt
streamlit run app.py
```

La app buscará automáticamente los CSV en `data/` o en la raíz del proyecto. También puedes subirlos desde la interfaz.

## CSV esperados

- `orders.csv`
- `order_items.csv`
- `customers.csv`
- `inventory.csv`
- `support_tickets.csv`
- `campaigns.csv`

Si falta algún CSV, la app no rompe: muestra un aviso y sigue con una tabla vacía.

## Calidad y normalización de datos

La carga de datos gestiona ruido típico:

- `order_value` como número, string, `€34,9`, coma decimal o nulo.
- SKUs inconsistentes con `canonicalize_sku()`:
  - `strip()`
  - `upper()`
  - `replace("_", "-")`
- Fechas inválidas o vacías.
- `inventory_incoming_eta` vacío.
- `customer_segment` nulo en pedidos.
- SKUs que no existen en inventario tras canonicalización.

## Cómo añadir API key

La app funciona sin API key mediante reglas y plantillas deterministas. Para mejorar la redacción de razones, impacto, soluciones sugeridas y resúmenes de tickets:

```bash
export ANTHROPIC_API_KEY="tu_api_key"
# o
export OPENAI_API_KEY="tu_api_key"
```

Opcionalmente puedes fijar modelo:

```bash
export ANTHROPIC_MODEL="claude-3-5-sonnet-latest"
export OPENAI_MODEL="gpt-4o-mini"
```

El scoring y el ranking **siempre son deterministas con Pandas**. La IA solo redacta mejor, no inventa datos y recibe contexto estructurado.

## Decisiones automatizables

`AI_AUTOMATED` se usa cuando la acción es de bajo riesgo, tiene confianza suficiente y no afecta a VIP, alto LTV, stock crítico, campañas sensibles o revenue relevante.

Ejemplos:

- `monitor_sku`
- `fix_data_quality_issue`
- `manual_review_order` como tarea interna
- `prioritize_support_ticket` si no es VIP/high LTV
- `contact_customer` solo si es informativo y no crítico
- `hold_commercial_push` solo como recomendación no ejecutiva

La app muestra estas acciones en **AI Actions Ready** con botón de simulación. No ejecuta cambios externos reales.

## Decisiones para agentes humanos

`HUMAN_AGENT_TICKET` se usa cuando hay sensibilidad operativa o de negocio:

- Cliente VIP o alto LTV.
- Ticket urgente o negativo.
- Campaña `high` o `very_high`.
- `pause_campaign`, `limit_campaign` o `reserve_stock_for_vip`.
- Stock disponible `<= 5`.
- Pedido en `payment_review`.
- Valor de pedido alto.
- Confianza `< 0.75`.
- Datos críticos faltantes o contradictorios.
- Impacto potencial en revenue, reputación o experiencia de cliente importante.

Cada ticket incluye:

- `ticket_id`
- prioridad: `critical`, `high`, `medium`, `low`
- owner
- tipo y target
- resumen
- solución sugerida
- evidencia
- rank de la acción relacionada
- confidence
- SLA sugerido

## Explicación del scoring

La app calcula scores de 0 a 100:

### `order_risk_score`
Sube por `payment_review`, envío express, bajo stock, cliente VIP o alto LTV, ticket abierto, ticket urgente/negativo, campaña activa, cantidad alta, valor alto, SKU no encontrado y datos incompletos.

### `customer_experience_risk_score`
Sube por cliente VIP, segmento `vip_customer`, `loyal_customer` o `at_risk_customer`, alto LTV, soporte urgente/negativo, express, pedido en estado sensible y `email_opt_in` para contacto proactivo.

### `inventory_risk_score`
Sube por stock bajo, reservas altas, `sell_through_rate_last_hour`, views, conversión, sin incoming units, ETA vacía/tarde y campaña activa.

Métrica clave:

```text
demand_pressure = product_page_views_last_hour * conversion_rate_last_hour
```

### `campaign_risk_score`
Sube por campaña activa, intensidad `high` o `very_high`, tráfico y conversión altos, target SKU con bajo stock, sell-through alto, sin incoming units y muchas órdenes del mismo `campaign_source`.

### `support_priority_score`
Sube por urgencia `urgent/high`, sentimiento negativo, VIP, alto LTV, express, bajo stock y palabras de riesgo en el mensaje: `necesito`, `urgente`, `regalo`, `antes del viernes`, `no veo movimiento`, `cambiar dirección`, `express`.

## Ranking global

Cada acción usa:

```text
priority_score =
  0.30 * risk_score
+ 0.20 * urgency_score
+ 0.20 * business_impact_score
+ 0.15 * customer_importance_score
+ 0.15 * campaign_or_inventory_pressure_score
```

Después se deduplican acciones similares. Por ejemplo, una acción de campaña puede cubrir muchos pedidos y una acción de inventario puede cubrir muchos pedidos afectados.

## Demo flow de 2 minutos para hackathon

1. Abrir la app y pulsar **Run Control Tower**.
2. Mostrar **Data Health**: normalización de SKUs, valores nulos, SKUs no encontrados y ETAs vacías.
3. Mostrar **Executive Summary**: cuántas acciones críticas, tickets humanos, AI actions, SKUs en riesgo y campañas a revisar.
4. Abrir **Top 10 Actions**: explicar que no son métricas, son decisiones priorizadas.
5. Abrir una acción crítica y enseñar:
   - evidencia,
   - score breakdown,
   - razón de AI vs agente humano.
6. Ir a **Human Agent Tickets**: enseñar resumen, solución sugerida y SLA.
7. Ir a **AI Actions Ready**: simular una acción de bajo riesgo.
8. Cerrar con **Inventory & Campaign Risk** para enseñar causa raíz: stock bajo + demanda + campaña activa.

## Criterio de éxito

Al ejecutar la app debe verse claramente que:

- Devuelve máximo 10 acciones.
- Diferencia acciones simples automatizables vs decisiones complejas para humanos.
- Genera tickets humanos con solución sugerida.
- Justifica cada decisión con evidencia.
- Maneja datos imperfectos.
- Prioriza impacto de negocio frente a dashboard pasivo.
