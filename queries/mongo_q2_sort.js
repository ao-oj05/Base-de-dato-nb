// =============================================================================
// Q2 — MongoDB: Massive Sort & Top-K (estrés de buffer / memoria de trabajo)
// =============================================================================
// Propósito:
//   Ordenar globalmente todos los pedidos completados de 2026 por importe
//   final descendente y retener los 1000 más altos. La etapa $sort fuerza a
//   MongoDB a mantener en memoria (o volcar a disco) el conjunto de resultados
//   completo antes de poder truncarlo con $limit.
//
//   Se proveen DOS variantes para medir el impacto del parámetro allowDiskUse:
//     Variante A — sin volcado: puede generar OOM con PROFILE_C (colección grande)
//     Variante B — con volcado: siempre termina pero es más lenta
//
// Uso desde MongoDB Shell:
//   mongosh benchmark queries/mongo_q2_sort.js
// =============================================================================


// =============================================================================
// VARIANTE A — allowDiskUse: false
// Ejecuta el sort completamente en RAM. Si el set intermedio supera 100 MB,
// MongoDB lanzará un error "Exceeded memory limit for $sort stage".
// Útil para medir el comportamiento bajo restricción de memoria (PROFILE_C).
// =============================================================================
print("--- Q2 Variante A: Sort sin volcado a disco (allowDiskUse: false) ---");

db.orders.aggregate(
  [
    // -------------------------------------------------------------------------
    // ETAPA 1: $match
    // Filtra pedidos con estado de pago "completed" y fecha >= 2026-01-01.
    // Si existe un índice compuesto { "payment.status": 1, "timestamp": 1 },
    // MongoDB puede usar IXSCAN y reducir el set antes del sort.
    // Sin índice, ejecuta COLLSCAN sobre toda la colección.
    // -------------------------------------------------------------------------
    {
      "$match": {
        "payment.status": "completed",
        "timestamp": { "$gte": "2026-01-01T00:00:00Z" }
      }
    },

    // -------------------------------------------------------------------------
    // ETAPA 2: $sort
    // Ordena descendentemente por importe final. Con colecciones grandes,
    // esta es la etapa más costosa: requiere mantener TODO el set filtrado
    // en memoria antes de entregar el primer resultado (blocking stage).
    // -------------------------------------------------------------------------
    { "$sort": { "payment.totals.final_total": -1 } },

    // -------------------------------------------------------------------------
    // ETAPA 3: $limit
    // Retiene solo los 1000 documentos con mayor importe.
    // MongoDB optimiza automáticamente $sort + $limit a un "top-K sort"
    // que mantiene solo K elementos en un heap, reduciendo el uso de memoria
    // de O(N) a O(K). Esta optimización solo aplica cuando $limit sigue
    // INMEDIATAMENTE a $sort sin etapas intermedias.
    // -------------------------------------------------------------------------
    { "$limit": 1000 },

    // -------------------------------------------------------------------------
    // ETAPA 4: $project
    // Devuelve solo los campos necesarios para el análisis.
    // Reduce el payload de red entre mongod y el cliente.
    // -------------------------------------------------------------------------
    {
      "$project": {
        "order_id":              1,
        "customer.id":           1,
        "payment.totals.final_total": 1,
        "_id":                   0
      }
    }
  ],
  // allowDiskUse: false — Fuerza ejecución en RAM. Puede fallar con datos grandes.
  { "allowDiskUse": false }
);


// =============================================================================
// VARIANTE B — allowDiskUse: true
// Idéntico pipeline pero permite volcado a disco (spill) cuando la etapa $sort
// supera el límite de 100 MB en RAM. Siempre completa, pero con mayor latencia
// cuando hay spill. Medir la diferencia de tiempo entre A y B cuantifica el
// costo del I/O de disco bajo restricción de memoria.
// =============================================================================
print("--- Q2 Variante B: Sort con volcado a disco (allowDiskUse: true) ---");

db.orders.aggregate(
  [
    {
      "$match": {
        "payment.status": "completed",
        "timestamp": { "$gte": "2026-01-01T00:00:00Z" }
      }
    },
    { "$sort": { "payment.totals.final_total": -1 } },
    { "$limit": 1000 },
    {
      "$project": {
        "order_id":                   1,
        "customer.id":                1,
        "payment.totals.final_total": 1,
        "_id":                        0
      }
    }
  ],
  // allowDiskUse: true — Permite spill. Siempre termina, pero puede ser más lenta.
  { "allowDiskUse": true }
);
