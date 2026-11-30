"""Static reference data for the product catalog (names, price ranges, attributes).

Pure constants: no randomness here. `atributos` drives the schemaless MongoDB
catalog, where attributes vary by category.
"""

COLORES = ["negro", "blanco", "azul", "rojo", "verde", "gris", "beige"]
ADJETIVOS = ["Pro", "Plus", "Classic", "Eco", "Ultra", "Lite", "Max", "Smart"]
MARCAS = ["Aurora", "Zenit", "Nimbus", "Volta", "Terra", "Kappa", "Orbita", "Lumen"]

PROVINCIAS = ["San Jose", "Alajuela", "Cartago", "Heredia", "Guanacaste", "Puntarenas", "Limon"]

# nombre, sustantivos, rango de precio (CRC), atributos del catalogo documental
CATEGORIAS = [
    {
        "nombre": "Ropa",
        "sustantivos": ["Camiseta", "Pantalon", "Vestido", "Chaqueta", "Zapatos"],
        "precio": (4000, 60000),
        "atributos": {
            "talla": ["XS", "S", "M", "L", "XL"],
            "color": COLORES,
            "material": ["algodon", "poliester", "lino", "mezclilla"],
        },
    },
    {
        "nombre": "Electronica",
        "sustantivos": ["Telefono", "Laptop", "Audifonos", "Tablet", "Monitor"],
        "precio": (15000, 650000),
        "atributos": {
            "ram_gb": [4, 8, 16, 32],
            "almacenamiento_gb": [64, 128, 256, 512, 1024],
            "garantia_meses": [6, 12, 24],
        },
    },
    {
        "nombre": "Hogar",
        "sustantivos": ["Lampara", "Cafetera", "Almohada", "Licuadora", "Silla"],
        "precio": (5000, 150000),
        "atributos": {
            "color": COLORES,
            "material": ["madera", "metal", "plastico", "vidrio"],
            "peso_kg": [0.5, 1, 2, 5, 10],
        },
    },
    {
        "nombre": "Libros",
        "sustantivos": ["Novela", "Manual", "Atlas", "Biografia", "Cuentos"],
        "precio": (3000, 30000),
        "atributos": {
            "idioma": ["es", "en"],
            "paginas": [120, 200, 320, 480, 640],
            "formato": ["tapa blanda", "tapa dura", "digital"],
        },
    },
    {
        "nombre": "Deportes",
        "sustantivos": ["Balon", "Mancuernas", "Bicicleta", "Raqueta", "Tenis"],
        "precio": (4000, 400000),
        "atributos": {
            "deporte": ["futbol", "ciclismo", "tenis", "gimnasio", "running"],
            "talla": ["S", "M", "L", "unica"],
            "color": COLORES,
        },
    },
    {
        "nombre": "Juguetes",
        "sustantivos": ["Muneco", "Rompecabezas", "Carrito", "Peluche", "Juego de mesa"],
        "precio": (2500, 80000),
        "atributos": {
            "edad_minima": [3, 5, 8, 12],
            "piezas": [10, 50, 100, 500, 1000],
            "requiere_baterias": [True, False],
        },
    },
    {
        "nombre": "Belleza",
        "sustantivos": ["Crema", "Perfume", "Shampoo", "Labial", "Serum"],
        "precio": (3000, 90000),
        "atributos": {
            "volumen_ml": [30, 50, 100, 250, 500],
            "tipo_piel": ["seca", "mixta", "grasa", "sensible"],
            "vegano": [True, False],
        },
    },
    {
        "nombre": "Mascotas",
        "sustantivos": ["Alimento", "Collar", "Cama", "Juguete masticable", "Transportadora"],
        "precio": (2500, 70000),
        "atributos": {
            "especie": ["perro", "gato", "ave", "pez"],
            "peso_kg": [1, 3, 7, 15],
            "etapa": ["cachorro", "adulto", "senior"],
        },
    },
    {
        "nombre": "Herramientas",
        "sustantivos": ["Taladro", "Martillo", "Sierra", "Llave inglesa", "Nivel"],
        "precio": (3500, 250000),
        "atributos": {
            "potencia_w": [300, 500, 750, 1200],
            "voltaje": [12, 18, 110, 220],
            "inalambrico": [True, False],
        },
    },
    {
        "nombre": "Alimentos",
        "sustantivos": ["Cafe", "Chocolate", "Miel", "Granola", "Aceite"],
        "precio": (1500, 25000),
        "atributos": {
            "peso_g": [100, 250, 500, 1000],
            "organico": [True, False],
            "vence_meses": [3, 6, 12, 18],
        },
    },
]
