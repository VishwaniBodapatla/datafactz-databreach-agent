"""names.py — the raw ingredients for fake people.

Just lists. No logic, no randomness.
We bundle our own lists instead of using the Faker library, because Faker's
output changes between versions — that would break reproducibility.

IMPORTANT: everything here is generic and invented. No real person's data.
"""

# ---- First names ------------------------------------------------------------
# Many of these have nicknames (see NICKNAMES), so the name-variant edge case
# has plenty of people to choose from.
FIRST_NAMES = [
    "Robert", "William", "James", "John", "Michael", "David", "Richard",
    "Thomas", "Charles", "Joseph", "Daniel", "Matthew", "Anthony", "Andrew",
    "Christopher", "Joshua", "Steven", "Edward", "Benjamin", "Samuel",
    "Nicholas", "Alexander", "Jonathan", "Timothy", "Patrick", "Gregory",
    "Raymond", "Kenneth", "Ronald", "Gerald", "Lawrence", "Frederick",
    "Elizabeth", "Katherine", "Margaret", "Jennifer", "Patricia", "Susan",
    "Rebecca", "Jessica", "Deborah", "Victoria", "Abigail", "Christina",
    "Alexandra", "Samantha", "Stephanie", "Kimberly", "Melissa", "Pamela",
    "Barbara", "Theresa", "Cynthia", "Jacqueline", "Allison", "Natalie",
    "Olivia", "Sophia", "Grace", "Hannah", "Chloe", "Maya", "Leah", "Nora",
    "Priya", "Arjun", "Wei", "Mei", "Hiroshi", "Yuki", "Carlos", "Lucia",
    "Mateo", "Sofia", "Diego", "Elena", "Omar", "Fatima", "Kwame", "Amara",
    "Andrei", "Irina", "Liam", "Aisha", "Tariq", "Ingrid", "Lars", "Noah",
]

# ---- Last names -------------------------------------------------------------
LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Wilson",
    "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee",
    "Thompson", "White", "Harris", "Clark", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill",
    "Flores", "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera",
    "Campbell", "Mitchell", "Carter", "Roberts", "Patel", "Kim", "Chen",
    "Okafor", "Novak", "Kowalski", "Fischer", "Larsen", "Haddad", "Singh",
    "Tanaka", "Silva", "Moreau", "Rossi", "Brennan", "Whitfield", "Ashby",
    "Calloway", "Pembroke", "Thornton", "Vasquez", "Delgado", "Hartley",
    "Lindqvist", "Mbeki", "Osei", "Ferreira", "Kaplan", "Sullivan", "Byrne",
    "Donovan", "Gallagher", "Keane", "Lachance", "Marchetti", "Nakamura",
]

# ---- Nicknames --------------------------------------------------------------
# Formal first name -> the informal names people actually use.
# Only people whose first name is a key here can get a NICKNAME alias.
NICKNAMES = {
    "Robert": ["Bob", "Rob", "Bobby"],
    "William": ["Bill", "Will", "Billy"],
    "James": ["Jim", "Jimmy", "Jamie"],
    "John": ["Jack", "Johnny"],
    "Michael": ["Mike", "Mikey"],
    "David": ["Dave", "Davey"],
    "Richard": ["Rick", "Dick", "Rich"],
    "Thomas": ["Tom", "Tommy"],
    "Charles": ["Chuck", "Charlie"],
    "Joseph": ["Joe", "Joey"],
    "Daniel": ["Dan", "Danny"],
    "Matthew": ["Matt"],
    "Anthony": ["Tony"],
    "Andrew": ["Andy", "Drew"],
    "Christopher": ["Chris", "Topher"],
    "Joshua": ["Josh"],
    "Steven": ["Steve"],
    "Edward": ["Ed", "Eddie", "Ted"],
    "Benjamin": ["Ben", "Benny"],
    "Samuel": ["Sam", "Sammy"],
    "Nicholas": ["Nick", "Nicky"],
    "Alexander": ["Alex", "Xander"],
    "Jonathan": ["Jon", "Johnny"],
    "Timothy": ["Tim", "Timmy"],
    "Patrick": ["Pat", "Paddy"],
    "Gregory": ["Greg"],
    "Raymond": ["Ray"],
    "Kenneth": ["Ken", "Kenny"],
    "Ronald": ["Ron", "Ronnie"],
    "Gerald": ["Jerry", "Gerry"],
    "Lawrence": ["Larry"],
    "Frederick": ["Fred", "Freddie"],
    "Elizabeth": ["Liz", "Beth", "Betsy", "Lizzie"],
    "Katherine": ["Kate", "Katie", "Kathy"],
    "Margaret": ["Maggie", "Peggy", "Meg"],
    "Jennifer": ["Jen", "Jenny"],
    "Patricia": ["Pat", "Patty", "Trish"],
    "Susan": ["Sue", "Susie"],
    "Rebecca": ["Becky", "Becca"],
    "Jessica": ["Jess", "Jessie"],
    "Deborah": ["Deb", "Debbie"],
    "Victoria": ["Vicky", "Tori"],
    "Abigail": ["Abby"],
    "Christina": ["Chris", "Tina"],
    "Alexandra": ["Alex", "Sasha", "Lexi"],
    "Samantha": ["Sam", "Sammy"],
    "Stephanie": ["Steph"],
    "Kimberly": ["Kim"],
    "Melissa": ["Mel", "Missy"],
    "Pamela": ["Pam"],
    "Barbara": ["Barb", "Babs"],
    "Theresa": ["Terri", "Tess"],
    "Cynthia": ["Cindy"],
    "Jacqueline": ["Jackie"],
    "Allison": ["Ally", "Allie"],
    "Natalie": ["Nat"],
}

# ---- Addresses --------------------------------------------------------------
STREET_NAMES = [
    "Oak", "Maple", "Cedar", "Pine", "Elm", "Willow", "Birch", "Walnut",
    "Chestnut", "Hickory", "Juniper", "Magnolia", "Sycamore", "Aspen",
    "Lakeview", "Hillcrest", "Riverside", "Meadow", "Orchard", "Sunset",
    "Highland", "Fairview", "Prospect", "Ridge", "Harbor", "Mill", "Park",
    "Church", "Spring", "Valley", "Forest", "Brookside", "Granite", "Linden",
]
STREET_TYPES = ["Street", "Avenue", "Road", "Lane", "Drive", "Court", "Way", "Place"]

# (city, state, first 3 digits of ZIP) — real city names, invented street + ZIP endings.
CITIES = [
    ("Dayton", "OH", "454"), ("Columbus", "OH", "432"), ("Toledo", "OH", "436"),
    ("Pittsburgh", "PA", "152"), ("Harrisburg", "PA", "171"), ("Erie", "PA", "165"),
    ("Albany", "NY", "122"), ("Rochester", "NY", "146"), ("Buffalo", "NY", "142"),
    ("Hartford", "CT", "061"), ("Providence", "RI", "029"), ("Burlington", "VT", "054"),
    ("Richmond", "VA", "232"), ("Raleigh", "NC", "276"), ("Charleston", "SC", "294"),
    ("Atlanta", "GA", "303"), ("Nashville", "TN", "372"), ("Louisville", "KY", "402"),
    ("Indianapolis", "IN", "462"), ("Madison", "WI", "537"), ("Des Moines", "IA", "503"),
    ("Omaha", "NE", "681"), ("Denver", "CO", "802"), ("Boise", "ID", "837"),
    ("Tucson", "AZ", "857"), ("Sacramento", "CA", "958"), ("Portland", "OR", "972"),
    ("Spokane", "WA", "992"), ("Austin", "TX", "787"), ("Tulsa", "OK", "741"),
]

# ---- Financial --------------------------------------------------------------
# Invented bank names — deliberately not real banks.
BANKS = [
    "Fifth Harbor Bank", "Granite Trust", "Prairie Federal Credit Union",
    "Bluewater Savings", "Keystone Mutual", "Northgate Bank & Trust",
    "Summit Ridge Credit Union", "Ironwood Financial",
]

# ---- Medical ----------------------------------------------------------------
MEDICAL_CONDITIONS = [
    "Type 2 diabetes", "Hypertension", "Asthma", "Migraine",
    "Hypothyroidism", "Generalized anxiety disorder", "Major depressive disorder",
    "Rheumatoid arthritis", "Atrial fibrillation", "Chronic kidney disease, stage 2",
    "Celiac disease", "Epilepsy", "Sleep apnea", "Osteoarthritis of the knee",
    "Pregnancy, second trimester", "Post-operative care, appendectomy",
]

# ---- Credentials --------------------------------------------------------------
# Password building blocks. Combined by generators.py into things like "Maple!2291".
PASSWORD_WORDS = [
    "Maple", "Falcon", "Sunrise", "Copper", "Harbor", "Velvet", "Summit",
    "Orbit", "Willow", "Thunder", "Garnet", "Meadow", "Cobalt", "Juniper",
]

# ---- The breached company (fictional) ----------------------------------------
COMPANY_NAME = "Northwind Meridian Health Services"
COMPANY_DOMAIN = "northwind-meridian.example"   # .example is reserved: never a real site

STAFF_JOB_TITLES = [
    "Benefits Coordinator", "Claims Specialist", "HR Generalist",
    "Customer Support Lead", "Payroll Administrator", "IT Service Desk Analyst",
    "Patient Accounts Manager", "Compliance Officer",
]

# ---- Email domains for individuals --------------------------------------------
# Only reserved example domains (RFC 2606). Never a real mailbox.
PERSONAL_EMAIL_DOMAINS = ["example.com", "example.org", "example.net"]

# ---- Clinicians (business contacts, NOT affected individuals) -------------------------
# Surnames deliberately absent from LAST_NAMES, so they never collide with a person.
PROVIDERS = [
    "Dr. Elaine Marsh", "Dr. Victor Osterman", "Dr. Priyanka Rao", "Dr. Samuel Whitcombe",
    "Dr. Helen Okoro", "Dr. Marcus Feld", "Dr. Naomi Castellano", "Dr. Owen Prescott",
]
CLINICS = [
    ("Northwind Meridian Family Medicine", "1200 Medical Park Drive, Columbus, OH 43215"),
    ("Northwind Meridian Orthopedics", "45 Riverfront Plaza, Pittsburgh, PA 15222"),
    ("Northwind Meridian Cardiology", "800 Wellness Way, Raleigh, NC 27607"),
    ("Northwind Meridian Urgent Care", "3100 Commerce Boulevard, Denver, CO 80216"),
]
# (CPT code, description) - procedure codes as they appear on claims and EOBs.
PROCEDURES = [
    ("99213", "Office visit, established patient, low complexity"),
    ("99214", "Office visit, established patient, moderate complexity"),
    ("99203", "Office visit, new patient"),
    ("80053", "Comprehensive metabolic panel"),
    ("80061", "Lipid panel"),
    ("85025", "Complete blood count with differential"),
    ("93000", "Electrocardiogram, routine"),
    ("71046", "Chest X-ray, 2 views"),
    ("97110", "Therapeutic exercise, 15 minutes"),
    ("90686", "Influenza vaccine, quadrivalent"),
]
