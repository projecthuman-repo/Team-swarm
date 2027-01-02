import { Body, Controller, Param, Put } from '@nestjs/common';
import { IsInt, Max, Min } from 'class-validator';
import type { StockItem } from './stock-item.entity.js';
import { StockService } from './stock.service.js';

export class CountStockDto {
  @IsInt()
  @Min(0)
  @Max(1_000_000)
  onHand: number;
}

@Controller('stock')
export class StockController {
  constructor(private readonly stock: StockService) {}

  @Put(':sku')
  count(
    @Param('sku') sku: string,
    @Body() body: CountStockDto,
  ): Promise<StockItem> {
    return this.stock.count(sku, body.onHand);
  }
}
