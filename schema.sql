-- يُنشئ التطبيق هذه الجداول تلقائيًا عند أول تشغيل. الملف للمرجع فقط.

CREATE TABLE auth_attempts (
	id SERIAL NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	key VARCHAR(200) NOT NULL, 
	ok BOOLEAN, 
	at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_auth_attempts_lookup ON auth_attempts (kind, key, at);

CREATE TABLE games (
	id SERIAL NOT NULL, 
	curriculum VARCHAR(10), 
	grade INTEGER, 
	term INTEGER, 
	title VARCHAR(200), 
	gtype VARCHAR(10), 
	questions TEXT, 
	url VARCHAR(500), 
	price INTEGER, 
	active BOOLEAN, 
	unit VARCHAR(120), 
	src VARCHAR(40), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

CREATE TABLE live_lessons (
	id SERIAL NOT NULL, 
	title VARCHAR(200), 
	curriculum VARCHAR(10), 
	grade INTEGER, 
	starts_at TIMESTAMP WITHOUT TIME ZONE, 
	url VARCHAR(500), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

CREATE TABLE password_resets (
	email VARCHAR(200) NOT NULL, 
	code_hash VARCHAR(300), 
	expires TIMESTAMP WITHOUT TIME ZONE, 
	tries INTEGER, 
	PRIMARY KEY (email)
);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	email VARCHAR(200) NOT NULL, 
	pw_hash VARCHAR(300) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	track VARCHAR(10), 
	grade INTEGER, 
	parent_email VARCHAR(200), 
	disabled BOOLEAN, 
	PRIMARY KEY (id), 
	UNIQUE (email)
);

CREATE TABLE activity_days (
	user_id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	PRIMARY KEY (user_id, day), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE answers (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	kind VARCHAR(10), 
	skill VARCHAR(20), 
	rule VARCHAR(30), 
	game_id INTEGER, 
	purchase_id INTEGER, 
	curriculum VARCHAR(10), 
	grade INTEGER, 
	term INTEGER, 
	q VARCHAR(300), 
	given VARCHAR(300), 
	ok BOOLEAN, 
	xp INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_answers_class_at ON answers (curriculum, grade, at);

CREATE INDEX ix_answers_user_at ON answers (user_id, at);

CREATE TABLE bookings (
	id SERIAL NOT NULL, 
	user_id INTEGER, 
	name VARCHAR(120), 
	phone VARCHAR(40), 
	track VARCHAR(40), 
	grade VARCHAR(60), 
	lesson_date DATE, 
	lesson_time VARCHAR(20), 
	hours INTEGER, 
	amount INTEGER, 
	status VARCHAR(20), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE game_unlocks (
	user_id INTEGER NOT NULL, 
	game_id INTEGER NOT NULL, 
	amount INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	mode VARCHAR(10), 
	PRIMARY KEY (user_id, game_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
);

CREATE TABLE materials (
	id SERIAL NOT NULL, 
	curriculum VARCHAR(10), 
	grade INTEGER, 
	kind VARCHAR(20), 
	title VARCHAR(200), 
	description TEXT, 
	filename VARCHAR(200), 
	mime VARCHAR(100), 
	data BYTEA, 
	uploaded_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	term INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(uploaded_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE orders (
	id SERIAL NOT NULL, 
	txn VARCHAR(40), 
	user_id INTEGER, 
	kind VARCHAR(10), 
	item TEXT, 
	amount INTEGER, 
	status VARCHAR(10), 
	payment_id VARCHAR(60), 
	login_used BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	paid_at TIMESTAMP WITHOUT TIME ZONE, 
	mode VARCHAR(10), 
	pay_url TEXT, 
	checked_at TIMESTAMP WITHOUT TIME ZONE, 
	delivered_at TIMESTAMP WITHOUT TIME ZONE, 
	note VARCHAR(200), 
	PRIMARY KEY (id), 
	UNIQUE (txn), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE progress (
	user_id INTEGER NOT NULL, 
	xp INTEGER, 
	games INTEGER, 
	tests INTEGER, 
	vocab_c INTEGER, 
	vocab_t INTEGER, 
	sent_c INTEGER, 
	sent_t INTEGER, 
	test_c INTEGER, 
	test_t INTEGER, 
	badges VARCHAR(100), 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE reviews (
	id SERIAL NOT NULL, 
	user_id INTEGER, 
	name VARCHAR(120), 
	text TEXT, 
	stars INTEGER, 
	approved BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE sessions (
	token_hash VARCHAR(64) NOT NULL, 
	user_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	expires TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (token_hash), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_sessions_user_id ON sessions (user_id);

CREATE TABLE subscriptions (
	user_id INTEGER NOT NULL, 
	until TIMESTAMP WITHOUT TIME ZONE, 
	amount_total INTEGER, 
	mode VARCHAR(10), 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE teacher_invites (
	id SERIAL NOT NULL, 
	email VARCHAR(200) NOT NULL, 
	code_hash VARCHAR(64) NOT NULL, 
	created_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	expires TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	used_by INTEGER, 
	used_at TIMESTAMP WITHOUT TIME ZONE, 
	revoked_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL, 
	FOREIGN KEY(used_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE test_purchases (
	id SERIAL NOT NULL, 
	user_id INTEGER, 
	curriculum VARCHAR(10), 
	grade INTEGER, 
	test_name VARCHAR(200), 
	amount INTEGER, 
	score INTEGER, 
	total INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	mode VARCHAR(10), 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE test_attempts (
	purchase_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	items TEXT NOT NULL, 
	done INTEGER, 
	score INTEGER, 
	started_at TIMESTAMP WITHOUT TIME ZONE, 
	finished_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (purchase_id), 
	FOREIGN KEY(purchase_id) REFERENCES test_purchases (id) ON DELETE CASCADE, 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
