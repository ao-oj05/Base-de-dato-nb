// =============================================================================
// Q1 — MongoDB: Unwind, Filter & Grouping (saturación de CPU)
// =============================================================================
// Propósito:
//   Simular una carga analítica pesada que desanida arrays embebidos,
//   aplica filtros sobre campos anidados y realiza agrupaciones con
//   agregaciones aritméticas. Esto estresa el pipeline de agregación
//   de MongoDB y satura la CPU en colecciones grandes.
//
// Estructura esperada de cada documento en `orders`:
//   {
//     customer: { geo: { country: "MX" }, ... },
//     items: [
//       { category: "Electronics", qty: 2, price: 99.99 },
//       ...
//     ],
//     ...
//   }
//
// Uso desde MongoDB Shell:
//   mongosh benchmark queries/mongo_q1_unwind.js
// =============================================================================

db.orders.aggregate(
  [
    // -------------------------------------------------------------------------
    // ETAPA 1: $unwind
    // Desanida el array `items` para que cada elemento del array se convierta
    // en un documento independiente. Con una colección de 500K pedidos y un
    // promedio de 5 items por pedido, esto genera ~2.5M documentos intermedios.
    // Es la etapa que más presión ejerce sobre la memoria y el disco.
    // -------------------------------------------------------------------------
    { "$unwind": "$items" },

    // -------------------------------------------------------------------------
    // ETAPA 2: $match
    // Filtra los items cuyo precio unitario supera los 50 USD.
    // Al estar DESPUÉS de $unwind (y no antes), el filtro no puede aprovechar
    // un índice compuesto sobre items.price a menos que exista un índice
    // multikey. Esto fuerza un COLLSCAN sobre los documentos intermedios.
    // -------------------------------------------------------------------------
    { "$match": { "items.price": { "$gt": 50 } } },

    // -------------------------------------------------------------------------
    // ETAPA 3: $group
    // Agrupa por (país del cliente, categoría del ítem) y calcula:
    //   - total_revenue: suma de (qty × price) por grupo
    //   - avg_revenue:   promedio de (qty × price) por grupo
    //   - count:         número de líneas de pedido en el grupo
    //
    // $multiply se usa dentro de $sum y $avg porque MongoDB no permite
    // expresiones complejas directamente en $sum sin la capa $multiply.
    // -------------------------------------------------------------------------
    {
      "$group": {
        "_id": {
          "country":  "$customer.geo.country",
          "category": "$items.category"
        },
        "total_revenue": {
          "$sum": { "$multiply": ["$items.qty", "$items.price"] }
        },
        "avg_revenue": {
          "$avg": { "$multiply": ["$items.qty", "$items.price"] }
        },
        "count": { "$sum": 1 }
      }
    }
  ],
  // ---------------------------------------------------------------------------
  // OPCIONES DEL PIPELINE
  // allowDiskUse: true — Permite volcar datos intermedios al disco cuando
  // el pipeline excede el límite de memoria de 100 MB por etapa.
  // Sin esto, la etapa $group puede lanzar un error con PROFILE_B y PROFILE_C.
  // ---------------------------------------------------------------------------
  { "allowDiskUse": true }
);
