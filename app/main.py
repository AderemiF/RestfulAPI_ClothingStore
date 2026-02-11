from fastapi import FastAPI, HTTPException
import os, psycopg
from psycopg.rows import dict_row
from decimal import Decimal

DATABASE_URL = os.getenv("DATABASE_URL")

app = FastAPI()

def get_conn():
    return psycopg.connect(DATABASE_URL, autocommit=True, row_factory=psycopg.rows.dict_row)

@app.get("/")
def get_root():
    return { "msg": "Clothing Store v0.1" }

# GET /categories 
@app.get("/categories")
def get_categories():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT category_id, name FROM categories ORDER BY category_id;")
        return cur.fetchall()

# GET /categories/{id}
@app.get("/categories/{category_id}")
def get_category(category_id: int):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT category_id, name FROM categories WHERE category_id = %s;", (category_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Category not found")
        return row

# POST /categories
@app.post("/categories", status_code=201)
def create_category(data: dict):
    name = data.get("name")
    if not name:
        raise HTTPException(status_code=400, detail="Missing 'name'")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO categories (name) VALUES (%s) RETURNING category_id, name;", (name,))
        return cur.fetchone()

# GET /products 
@app.get("/products")
def get_categories():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
                SELECT p.name AS product_name, c.name AS category_name, p.price, p.stock
                FROM products AS p
                INNER JOIN categories AS c
                ON p.category_id = c.category_id""")
        return cur.fetchall()
    
# POST /orders
@app.post("/orders", status_code=201)
def create_order(data: dict):
    customer_id = data.get("customer_id")
    product_id = data.get("product_id")
    quantity = data.get("quantity")

    if not all([customer_id, product_id, quantity]):
        raise HTTPException(status_code=400, detail="Missing customer_id, product_id, or quantity")

    try:
        quantity = int(quantity)
        if quantity <= 0:
            raise HTTPException(status_code=400, detail="Quantity must be greater than 0")
    except ValueError:
        raise HTTPException(status_code=400, detail="Quantity must be an integer")

    with get_conn() as conn, conn.cursor() as cur:

        # 1) Fetch product info and lock row
        cur.execute(
            """
            SELECT name, price, stock
            FROM products
            WHERE product_id = %s
            FOR UPDATE;
            """,
            (product_id,)
        )
        product = cur.fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")

        product_name = product['name']
        price = float(product['price'])
        stock = int(product['stock'])
        quantity = int(quantity)

        # 2) Check stock
        if stock < quantity:
            raise HTTPException(status_code=400, detail="Insufficient stock")

        # 3) Insert order
        cur.execute(
            """
            INSERT INTO orders (customer_id)
            VALUES (%s)
            RETURNING order_id, customer_id, order_date;
            """,
            (customer_id,)
        )
        order_row = cur.fetchone()
        if not order_row:
            raise HTTPException(status_code=500, detail="Failed to create order")

        order_id = int(order_row['order_id'])
        customer_id = int(order_row['customer_id'])
        order_date = order_row['order_date']

        # 4) Insert order item
        cur.execute(
            """
            INSERT INTO order_items (order_id, product_id, quantity)
            VALUES (%s, %s, %s)
            RETURNING order_item_id;
            """,
            (order_id, product_id, quantity)
        )
        order_item_id =  int(cur.fetchone()['order_item_id'])

        # 5) Decrement product stock
        cur.execute(
            """
            UPDATE products
            SET stock = stock - %s
            WHERE product_id = %s;
            """,
            (quantity, product_id)
        )

        total_price = price * quantity

        # 6) Return enriched order info
        return {
            "order_id": order_id,
            "customer_id": customer_id,
            "order_date": order_date,
            "items": [
                {
                    "order_item_id": order_item_id,
                    "product_id": product_id,
                    "product_name": product_name,
                    "price": price,
                    "quantity": quantity,
                    "total_price": total_price
                }
            ]
        }
    
# GET /statistics/customers 
@app.get("/statistics/customers")
def customer_statistics():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT
                c.customer_id,
                c.first_name || ' ' || c.last_name AS full_name,
                c.email,
                COUNT(DISTINCT o.order_id) AS order_count,
                COALESCE(SUM(oi.quantity * p.price), 0) AS total_spent,
                CASE WHEN COUNT(DISTINCT o.order_id) > 0
                     THEN SUM(oi.quantity * p.price) / COUNT(DISTINCT o.order_id)
                     ELSE 0 END AS avg_order_value
            FROM customers c
            LEFT JOIN orders o ON c.customer_id = o.customer_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            LEFT JOIN products p ON oi.product_id = p.product_id
            GROUP BY c.customer_id, c.first_name, c.last_name, c.email
            ORDER BY total_spent DESC;
        """)
        return cur.fetchall()

# GET /statistics/products    
@app.get("/statistics/products")
def product_statistics():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT
                p.product_id,
                p.name AS product_name,
                COUNT(DISTINCT oi.order_id) AS order_count,
                SUM(oi.quantity) AS total_quantity,
                SUM(oi.quantity * p.price) AS total_revenue,
                AVG(p.price) AS avg_price
            FROM products p
            INNER JOIN order_items oi ON p.product_id = oi.product_id
            INNER JOIN orders o ON oi.order_id = o.order_id
            GROUP BY p.product_id, p.name
            ORDER BY total_revenue DESC;
        """)
        return cur.fetchall()