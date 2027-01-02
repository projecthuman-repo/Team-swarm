import { Controller, Get, Param } from "@nestjs/common";
import type { Request } from "express";
import { Pool } from "pg";

const pool = new Pool();

export async function search(request: Request) {
  const name = request.query.name;
  // ruleid: sql-from-input
  await pool.query(`select * from orders where customer = '${name}'`);

  const order = "select * from orders order by " + request.body.column;
  // ruleid: sql-from-input
  await pool.query(order);

  // ok: sql-from-input
  await pool.query("select * from orders where customer = $1", [name]);

  // ok: sql-from-input
  await pool.query(`select * from orders limit ${Number(request.query.limit)}`);
}

@Controller("orders")
export class OrdersController {
  @Get(":id")
  one(@Param("id") id: string) {
    // ruleid: sql-from-input
    return pool.query(`select * from orders where id = ${id}`);
  }
}
