export const catalog = {
  industrial: ['Промзоны','#b2a7c3'],
  park: ['Парки и скверы','#9acfa3'],
  water: ['Вода','#80bde6'],
  residential: ['Жилые здания','#d4c6b3'],
  road: ['Дороги','#9d9a92'],
  foot: ['Пешеходные пути','#b4906a'],
  parking: ['Парковки','#818893'],
  metro: ['Станции метро','#233a91'],
  entrance: ['Входы в метро','#4f63d8'],
  stop: ['Остановки','#337cb5'],
  grocery: ['Продукты','#db8419'],
  pharmacy: ['Аптеки','#059577'],
  health: ['Медицина','#d04962'],
  school: ['Школы','#9756bd'],
  kindergarten: ['Детские сады','#ca65a6'],
  sport: ['Спорт и фитнес','#148495'],
  football: ['Футбольные поля','#4d8529'],
  food: ['Кафе и рестораны','#c26038'],
  boundary: ['Границы','#4a40ac'],
  poi_buffer: ['Буфер 3 км','#c16c2b'],
  graph_buffer: ['Буфер 5 км','#367775'],
  cover: ['WorldCover · 2021','#558563']
}
export type Key = keyof typeof catalog
export const keys = Object.keys(catalog) as Key[]
export const places: [string,number,number][] = [
  ['Центр',30.349,59.932], ['Приморский',30.251,60.008], ['Купчино',30.374,59.864],
  ['Мурино',30.435,60.051], ['Кудрово',30.513,59.908]
]
