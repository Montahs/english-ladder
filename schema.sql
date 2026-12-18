-- يُنشئ التطبيق هذه الجداول تلقائيًا عند أول تشغيل. الملف للمرجع فقط.

CREATE TABLE users (
	id SERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	email VARCHAR(200) NOT NULL, 
	pw_hash VARCHAR(300) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (email)
);

CREATE TABLE activity_days (
	user_id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	PRIMARY KEY (user_id, day), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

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
	PRIMARY KEY (id), 
	FOREIGN KEY(uploaded_by) REFERENCES users (id) ON DELETE SET NULL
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
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

