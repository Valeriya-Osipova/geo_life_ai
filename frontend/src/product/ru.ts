export const ru={
 sections:[
 ['Транспорт','entrance','stop','parking'],['Повседневная инфраструктура','grocery','mall','food'],
 ['Спорт и активность','fitness','football'],['Природа и зелёные зоны','park','green','water'],
 ['Семья и образование','school','kindergarten'],['Медицина','health','pharmacy'],
 ['Окружение','road','industry','housing','built']],
 reasons:{outside_snap_limit:'нет пешеходных узлов в радиусе 100 м',blocked_connectors:'подход к сети преграждён',
 isolated_component:'на доступной части сети нет объекта',no_directed_path:'нет пути с учётом направлений',
 no_valid_pixels:'нет данных спутникового слоя',no_mapped_target:'нет в выборке',no_access_point:'неизвестен вход',
 no_source_geometry:'нет геометрии объекта',not_computed:'ещё не рассчитано'} as Record<string,string>,
 status:{eligible:'Подходит',rejected:'Нарушено обязательное условие',unknown_required:'Не удалось проверить условие',
 incomplete:'Недостаточно данных',inactive:'Нет активных критериев'} as Record<string,string>,
 labels:{entrance_min:'Метро',stop_min:'Остановка транспорта',food_min:'Кафе и рестораны',green:'Доля зелени',major_road:'До крупных дорог'} as Record<string,string>,
 importance:['Только условие','Низкая','Ниже средней','Средняя','Высокая','Очень высокая'],
 number:(v:number|null)=>v==null?'—':v.toLocaleString('ru-RU',{maximumFractionDigits:2})
}
