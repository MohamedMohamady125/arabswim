"""Seed data for swimming zones (top administrative divisions) and the
Regional meet classification. Idempotent: safe to run repeatedly, keyed on
(country, name). Used by migration 0002 and callable directly."""

DIVISIONS = {
    'EGY': [  # 27 governorates
        'Cairo', 'Giza', 'Alexandria', 'Dakahlia', 'Red Sea', 'Beheira',
        'Fayoum', 'Gharbia', 'Ismailia', 'Menofia', 'Minya', 'Qalyubia',
        'New Valley', 'Suez', 'Aswan', 'Assiut', 'Beni Suef', 'Port Said',
        'Damietta', 'Sharqia', 'South Sinai', 'Kafr El Sheikh', 'Matrouh',
        'Luxor', 'Qena', 'North Sinai', 'Sohag',
    ],
    'TUN': [  # 24 governorates
        'Ariana', 'Béja', 'Ben Arous', 'Bizerte', 'Gabès', 'Gafsa',
        'Jendouba', 'Kairouan', 'Kasserine', 'Kebili', 'Kef', 'Mahdia',
        'Manouba', 'Medenine', 'Monastir', 'Nabeul', 'Sfax', 'Sidi Bouzid',
        'Siliana', 'Sousse', 'Tataouine', 'Tozeur', 'Tunis', 'Zaghouan',
    ],
    'ALG': [  # 58 wilayas
        'Adrar', 'Chlef', 'Laghouat', 'Oum El Bouaghi', 'Batna', 'Béjaïa',
        'Biskra', 'Béchar', 'Blida', 'Bouira', 'Tamanrasset', 'Tébessa',
        'Tlemcen', 'Tiaret', 'Tizi Ouzou', 'Algiers', 'Djelfa', 'Jijel',
        'Sétif', 'Saïda', 'Skikda', 'Sidi Bel Abbès', 'Annaba', 'Guelma',
        'Constantine', 'Médéa', 'Mostaganem', "M'Sila", 'Mascara', 'Ouargla',
        'Oran', 'El Bayadh', 'Illizi', 'Bordj Bou Arréridj', 'Boumerdès',
        'El Tarf', 'Tindouf', 'Tissemsilt', 'El Oued', 'Khenchela',
        'Souk Ahras', 'Tipaza', 'Mila', 'Aïn Defla', 'Naâma', 'Aïn Témouchent',
        'Ghardaïa', 'Relizane', 'Timimoun', 'Bordj Badji Mokhtar',
        'Ouled Djellal', 'Béni Abbès', 'In Salah', 'In Guezzam', 'Touggourt',
        'Djanet', "El M'Ghair", 'El Meniaa',
    ],
    'MAR': [  # 12 regions
        'Tanger-Tétouan-Al Hoceïma', 'Oriental', 'Fès-Meknès',
        'Rabat-Salé-Kénitra', 'Béni Mellal-Khénifra', 'Casablanca-Settat',
        'Marrakesh-Safi', 'Drâa-Tafilalet', 'Souss-Massa', 'Guelmim-Oued Noun',
        'Laâyoune-Sakia El Hamra', 'Dakhla-Oued Ed-Dahab',
    ],
}


def seed_divisions():
    """Create one Zone per division for each country that exists, the
    'Regional' classification, and the hidden-by-default 'zones' feature
    flag. Returns the number of zones created."""
    from core.models import Country, SiteFeature
    from championships.models import Classification
    from .models import Zone

    created = 0
    for code, names in DIVISIONS.items():
        country = Country.objects.filter(code=code).first()
        if not country:
            continue
        for name in names:
            _, was_created = Zone.objects.get_or_create(country=country, name=name)
            created += int(was_created)

    if not Classification.objects.filter(name__iexact='Regional').exists():
        Classification.objects.create(name='Regional')
    SiteFeature.objects.get_or_create(key='zones', defaults={'enabled': False})
    return created
